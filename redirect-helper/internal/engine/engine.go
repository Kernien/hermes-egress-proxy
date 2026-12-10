// Package engine wires WinDivert to a local relay so that TCP from selected
// processes is transparently forwarded through an upstream SOCKS5/HTTP proxy.
//
// How it works:
//
//   - A NETWORK-layer handle captures outbound TCP. For each new connection we
//     look up the owning PID synchronously via the OS TCP table (no racing
//     against socket events). If it belongs to a target, we NAT the destination
//     to our local relay (mirroring the local IP, swapping the port to
//     relayPort) and remember the original destination keyed by (srcIP, srcPort).
//   - Reply packets from the relay are rewritten to look like they came from the
//     real server and injected inbound on the app's real interface, so the
//     target's TCP stack never notices the detour.
//   - The relay accepts the redirected connection, looks up the original
//     destination, dials it through the upstream proxy, and splices the streams.
package engine

import (
	"context"
	"encoding/binary"
	"fmt"
	"io"
	"net"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"golang.org/x/sys/windows"

	"hermes-egress-proxy/redirect-helper/internal/config"
	"hermes-egress-proxy/redirect-helper/internal/procs"
	"hermes-egress-proxy/redirect-helper/internal/proxy"
	"hermes-egress-proxy/redirect-helper/internal/wd"
)

const relayPort uint16 = 47653 // fixed local relay port

type natKey struct {
	ip   uint32
	port uint16
}

type natVal struct {
	dstIP    uint32
	dstPort  uint16
	ifIdx    uint32 // real interface of the original outbound packet
	subIfIdx uint32
}

// Engine runs the capture + relay until Stop is called.
type Engine struct {
	up           proxy.Config
	logf         func(string, ...any)
	upstreamIPs  map[uint32]bool
	upstreamPort uint16

	specMu sync.RWMutex
	spec   []config.Target // apps to proxy, matched by name/path each refresh

	mu           sync.RWMutex
	targets      map[uint32]bool // resolved PIDs (roots + descendants)
	matchedRoots int

	tblMu    sync.Mutex
	tcpTable map[uint16]uint32 // local port -> owning PID (OS TCP table snapshot)
	tblAt    time.Time

	natMu sync.Mutex
	nat   map[natKey]natVal

	netH *wd.Handle
	ln   net.Listener

	stop   chan struct{}
	wg     sync.WaitGroup
	closed bool
}

// New creates an engine that proxies the given apps (matched by name/path,
// including their descendants) through up. logf receives status lines.
func New(up proxy.Config, spec []config.Target, logf func(string, ...any)) *Engine {
	if logf == nil {
		logf = func(string, ...any) {}
	}
	return &Engine{
		up:           up,
		spec:         spec,
		logf:         logf,
		upstreamIPs:  upstreamIPs(up),
		upstreamPort: upstreamPort(up),
		targets:      map[uint32]bool{},
		tcpTable:     map[uint16]uint32{},
		nat:          map[natKey]natVal{},
		stop:         make(chan struct{}),
	}
}

func upstreamIPs(up proxy.Config) map[uint32]bool {
	host, _, err := net.SplitHostPort(up.Addr)
	if err != nil {
		return map[uint32]bool{}
	}
	result := make(map[uint32]bool)
	addresses, _ := net.LookupIP(host)
	for _, ip := range addresses {
		if ip4 := ip.To4(); ip4 != nil {
			result[binary.BigEndian.Uint32(ip4)] = true
		}
	}
	return result
}

func upstreamPort(up proxy.Config) uint16 {
	_, port, err := net.SplitHostPort(up.Addr)
	if err != nil {
		return 0
	}
	value, err := strconv.ParseUint(port, 10, 16)
	if err != nil {
		return 0
	}
	return uint16(value)
}

func (e *Engine) isUpstreamDestination(ip uint32, port uint16) bool {
	return port == e.upstreamPort && e.upstreamIPs[ip]
}

// SetTargets replaces the set of apps to proxy while running.
func (e *Engine) SetTargets(spec []config.Target) {
	e.specMu.Lock()
	e.spec = spec
	e.specMu.Unlock()
	e.refreshTargets()
}

// Start opens the WinDivert handle and the relay, then begins capturing.
func (e *Engine) Start() error {
	e.refreshTargets()
	e.refreshTable()

	ln, err := listenRelay()
	if err != nil {
		return fmt.Errorf("relay listen (is another instance running?): %w", err)
	}
	e.ln = ln

	netH, err := wd.Open("outbound and ip and tcp", wd.LayerNetwork, 0, 0)
	if err != nil {
		ln.Close()
		return fmt.Errorf("open network layer: %w", err)
	}
	e.netH = netH

	e.wg.Add(3)
	go e.acceptLoop()
	go e.networkLoop()
	go e.maintenanceLoop()

	e.mu.RLock()
	nt := len(e.targets)
	e.mu.RUnlock()
	e.logf("engine started: relay on 127.0.0.1:%d, upstream %s, %d target process(es) now running",
		relayPort, e.up.Addr, nt)
	if nt == 0 {
		e.logf("note: no matching processes are running yet — they'll be proxied as soon as they start")
	}
	return nil
}

// Stop tears everything down.
func (e *Engine) Stop() {
	e.mu.Lock()
	if e.closed {
		e.mu.Unlock()
		return
	}
	e.closed = true
	e.mu.Unlock()

	close(e.stop)
	if e.netH != nil {
		e.netH.Shutdown(0)
		e.netH.Close()
	}
	if e.ln != nil {
		e.ln.Close()
	}
	e.wg.Wait()
	e.logf("engine stopped")
}

// listenRelay binds the relay port with SO_REUSEADDR and a few retries so a
// quick restart (or a lingering TIME_WAIT from a prior instance) doesn't fail.
func listenRelay() (net.Listener, error) {
	lc := net.ListenConfig{
		Control: func(network, address string, c syscall.RawConn) error {
			var serr error
			if err := c.Control(func(fd uintptr) {
				serr = windows.SetsockoptInt(windows.Handle(fd),
					windows.SOL_SOCKET, windows.SO_REUSEADDR, 1)
			}); err != nil {
				return err
			}
			return serr
		},
	}
	addr := fmt.Sprintf("0.0.0.0:%d", relayPort)
	var lastErr error
	for i := 0; i < 4; i++ {
		ln, err := lc.Listen(context.Background(), "tcp", addr)
		if err == nil {
			return ln, nil
		}
		lastErr = err
		time.Sleep(300 * time.Millisecond)
	}
	return nil, lastErr
}

func (e *Engine) stopping() bool {
	select {
	case <-e.stop:
		return true
	default:
		return false
	}
}

// refreshTargets resolves the app spec to a concrete PID set (matched by name,
// refined by path) plus all descendants, so a restarted process is re-matched
// under its new PID.
func (e *Engine) refreshTargets() {
	e.specMu.RLock()
	spec := e.spec
	e.specMu.RUnlock()

	// Match by executable name (case-insensitive) for the GUI picker. Headless
	// callers should provide a PID: unlike a generic name such as python.exe,
	// that scopes capture to one known Hermes process tree.
	want := make(map[string]bool)
	var roots []uint32
	for _, t := range spec {
		if t.PID != 0 {
			roots = append(roots, t.PID)
			continue
		}
		if t.Name != "" {
			want[strings.ToLower(cleanName(t.Name))] = true
		}
	}

	list, _ := procs.List()
	for _, p := range list {
		if want[strings.ToLower(p.Name)] {
			roots = append(roots, p.PID)
		}
	}

	set := procs.Descendants(roots...)
	e.mu.Lock()
	prev := e.matchedRoots
	e.matchedRoots = len(roots)
	e.targets = set
	e.mu.Unlock()
	if len(roots) != prev {
		e.logf("targets resolved: %d matching process(es), %d incl. children", len(roots), len(set))
	}
}

// cleanName strips any legacy "  (+N)" display suffix that older builds saved
// into target names.
func cleanName(name string) string {
	if i := strings.Index(name, "  (+"); i >= 0 {
		return strings.TrimSpace(name[:i])
	}
	return name
}

func (e *Engine) isTarget(pid uint32) bool {
	e.mu.RLock()
	defer e.mu.RUnlock()
	return e.targets[pid]
}

func (e *Engine) refreshTable() {
	tbl := procs.TCPTable()
	e.tblMu.Lock()
	e.tcpTable = tbl
	e.tblAt = time.Now()
	e.tblMu.Unlock()
}

// shouldRedirect decides whether an outbound packet from the given local port
// belongs to a target process. For a new connection (SYN) whose port is not yet
// in our cached table, it refreshes the table on the spot so the very first
// packet is caught — this is what removes the old socket-event race.
func (e *Engine) shouldRedirect(port uint16, isSyn bool) bool {
	e.mu.RLock()
	noTargets := len(e.targets) == 0
	e.mu.RUnlock()
	if noTargets {
		return false // nothing to proxy; skip all table work
	}
	e.tblMu.Lock()
	pid, ok := e.tcpTable[port]
	if !ok && isSyn {
		e.tcpTable = procs.TCPTable()
		e.tblAt = time.Now()
		pid = e.tcpTable[port]
	}
	e.tblMu.Unlock()
	return pid != 0 && e.isTarget(pid)
}

// maintenanceLoop refreshes targets + the TCP table and expires NAT entries.
func (e *Engine) maintenanceLoop() {
	defer e.wg.Done()
	t := time.NewTicker(1 * time.Second)
	defer t.Stop()
	for {
		select {
		case <-e.stop:
			return
		case <-t.C:
			e.refreshTargets()
			e.refreshTable()
			// Cap NAT growth; stale entries are harmless but bounded.
			e.natMu.Lock()
			if len(e.nat) > 8192 {
				e.nat = map[natKey]natVal{}
			}
			e.natMu.Unlock()
		}
	}
}

// networkLoop captures outbound TCP and performs the redirect/NAT. It is
// resilient: a transient Recv error is logged and retried rather than killing
// capture.
func (e *Engine) networkLoop() {
	defer e.wg.Done()
	buf := make([]byte, 65535)
	var addr wd.Address
	errCount := 0
	for {
		if e.stopping() {
			return
		}
		n, err := e.netH.Recv(buf, &addr)
		if err != nil {
			if e.stopping() {
				return
			}
			errCount++
			if errCount <= 3 || errCount%200 == 0 {
				e.logf("capture recv error: %v (retrying)", err)
			}
			time.Sleep(20 * time.Millisecond)
			continue
		}
		errCount = 0
		e.handlePacket(buf[:n], &addr)
	}
}

func (e *Engine) handlePacket(pkt []byte, addr *wd.Address) {
	if addr.Impostor() {
		e.netH.Send(pkt, addr)
		return
	}
	ip, ok := parseIPv4TCP(pkt)
	if !ok {
		e.netH.Send(pkt, addr)
		return
	}

	switch {
	case ip.srcPort == relayPort:
		// Reply from the relay back to the app: restore the real server address
		// and deliver it inbound on the app's real interface.
		key := natKey{ip: ip.dstIP, port: ip.dstPort}
		e.natMu.Lock()
		orig, found := e.nat[key]
		e.natMu.Unlock()
		if found {
			setIP(pkt, 12, orig.dstIP)
			setPort(pkt, ip.ihl, 0, orig.dstPort)
			addr.SetOutbound(false)
			addr.SetLoopback(false)
			addr.SetNetIfIdx(orig.ifIdx)
			addr.SetNetSubIfIdx(orig.subIfIdx)
			wd.CalcChecksums(pkt, addr)
		}
		e.netH.Send(pkt, addr)

	case ip.dstPort == relayPort:
		// Already redirected (app -> relay): pass through to the listener.
		e.netH.Send(pkt, addr)

	case !isLoopback(ip.dstIP) && !e.isUpstreamDestination(ip.dstIP, ip.dstPort) && e.shouldRedirect(ip.srcPort, ip.synOnly):
		// App -> server from a target process: redirect to the relay.
		key := natKey{ip: ip.srcIP, port: ip.srcPort}
		e.natMu.Lock()
		_, existed := e.nat[key]
		e.nat[key] = natVal{
			dstIP:    ip.dstIP,
			dstPort:  ip.dstPort,
			ifIdx:    addr.NetIfIdx(),
			subIfIdx: addr.NetSubIfIdx(),
		}
		e.natMu.Unlock()
		if !existed {
			e.logf("redirect: local port %d -> %s:%d (via relay)",
				ip.srcPort, uint32ToIP(ip.dstIP), ip.dstPort)
		}
		setIP(pkt, 16, ip.srcIP) // dst = local IP (mirror)
		setPort(pkt, ip.ihl, 2, relayPort)
		addr.SetLoopback(true)
		wd.CalcChecksums(pkt, addr)
		e.netH.Send(pkt, addr)

	default:
		e.netH.Send(pkt, addr)
	}
}

// acceptLoop handles connections the redirect steered into the relay.
func (e *Engine) acceptLoop() {
	defer e.wg.Done()
	for {
		c, err := e.ln.Accept()
		if err != nil {
			if e.stopping() {
				return
			}
			time.Sleep(20 * time.Millisecond)
			continue
		}
		go e.serve(c)
	}
}

func (e *Engine) serve(c net.Conn) {
	defer c.Close()
	ra, ok := c.RemoteAddr().(*net.TCPAddr)
	if !ok {
		return
	}
	key := natKey{ip: ipToUint32(ra.IP), port: uint16(ra.Port)}
	e.natMu.Lock()
	orig, found := e.nat[key]
	e.natMu.Unlock()
	if !found {
		e.logf("relay: no NAT entry for %s (dropped)", ra)
		return
	}
	dstIP := uint32ToIP(orig.dstIP)
	buffered, host := inspectTLSClientHello(c)
	defer buffered.Close()
	if host == "" {
		host = dstIP.String()
	}
	up, err := e.up.DialTarget(host, dstIP.String(), orig.dstPort)
	if err != nil {
		e.logf("upstream dial %s (%s):%d failed: %v", host, dstIP, orig.dstPort, err)
		return
	}
	defer up.Close()
	e.logf("proxying %s -> %s:%d", ra, host, orig.dstPort)
	splice(buffered, up)
}

// splice copies both directions and waits for both to finish, half-closing so a
// one-way EOF doesn't truncate the other direction.
func splice(a, b net.Conn) {
	done := make(chan struct{}, 2)
	cp := func(dst, src net.Conn) {
		io.Copy(dst, src)
		if cw, ok := dst.(interface{ CloseWrite() error }); ok {
			cw.CloseWrite()
		}
		done <- struct{}{}
	}
	go cp(a, b)
	go cp(b, a)
	<-done
	<-done
}

// --- IPv4 / TCP parsing helpers ---

type ipv4tcp struct {
	ihl     int
	srcIP   uint32
	dstIP   uint32
	srcPort uint16
	dstPort uint16
	synOnly bool // SYN set, ACK clear => new outbound connection
}

func parseIPv4TCP(b []byte) (ipv4tcp, bool) {
	var r ipv4tcp
	if len(b) < 20 || b[0]>>4 != 4 {
		return r, false
	}
	ihl := int(b[0]&0x0f) * 4
	if ihl < 20 || len(b) < ihl+20 {
		return r, false
	}
	if b[9] != 6 { // TCP
		return r, false
	}
	r.ihl = ihl
	r.srcIP = binary.BigEndian.Uint32(b[12:16])
	r.dstIP = binary.BigEndian.Uint32(b[16:20])
	r.srcPort = binary.BigEndian.Uint16(b[ihl : ihl+2])
	r.dstPort = binary.BigEndian.Uint16(b[ihl+2 : ihl+4])
	flags := b[ihl+13]
	r.synOnly = flags&0x02 != 0 && flags&0x10 == 0
	return r, true
}

func setIP(b []byte, off int, v uint32) { binary.BigEndian.PutUint32(b[off:off+4], v) }
func setPort(b []byte, ihl, off int, v uint16) {
	binary.BigEndian.PutUint16(b[ihl+off:ihl+off+2], v)
}

func isLoopback(ip uint32) bool { return ip>>24 == 127 }

func ipToUint32(ip net.IP) uint32 {
	ip4 := ip.To4()
	if ip4 == nil {
		return 0
	}
	return binary.BigEndian.Uint32(ip4)
}

func uint32ToIP(v uint32) net.IP {
	var b [4]byte
	binary.BigEndian.PutUint32(b[:], v)
	return net.IPv4(b[0], b[1], b[2], b[3])
}
