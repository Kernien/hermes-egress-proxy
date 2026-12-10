// Package proxy dials a target host through an upstream SOCKS5 or HTTP CONNECT
// proxy. Only the client side we need for the relay is implemented.
package proxy

import (
	"bufio"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"net"
	"strconv"
	"strings"
	"time"
)

// Kind is the upstream proxy protocol.
type Kind int

const (
	SOCKS5 Kind = iota
	HTTP        // HTTP CONNECT
)

// Config describes the upstream proxy.
type Config struct {
	Kind     Kind
	Addr     string // host:port of the proxy
	User     string
	Password string
}

// ParseURL accepts socks5://[user:pass@]host:port or http://[user:pass@]host:port.
func ParseURL(raw string) (Config, error) {
	var c Config
	raw = strings.TrimSpace(raw)
	scheme := "socks5"
	if i := strings.Index(raw, "://"); i >= 0 {
		scheme = strings.ToLower(raw[:i])
		raw = raw[i+3:]
	}
	switch scheme {
	case "socks5", "socks", "socks5h":
		c.Kind = SOCKS5
	case "http", "https", "connect":
		c.Kind = HTTP
	default:
		return c, fmt.Errorf("unknown proxy scheme %q", scheme)
	}
	if at := strings.LastIndex(raw, "@"); at >= 0 {
		cred := raw[:at]
		raw = raw[at+1:]
		if colon := strings.Index(cred, ":"); colon >= 0 {
			c.User = cred[:colon]
			c.Password = cred[colon+1:]
		} else {
			c.User = cred
		}
	}
	if raw == "" {
		return c, errors.New("empty proxy address")
	}
	c.Addr = raw
	return c, nil
}

// ParseLine parses the in-memory compatibility form "ip:port[:login:pass]"
// for the given scheme ("socks5" or "http"). It does not persist credentials.
func ParseLine(scheme, line string) (Config, error) {
	var c Config
	switch strings.ToLower(strings.TrimSpace(scheme)) {
	case "http", "https", "connect":
		c.Kind = HTTP
	default:
		c.Kind = SOCKS5
	}
	parts := strings.SplitN(strings.TrimSpace(line), ":", 4)
	if len(parts) < 2 || parts[0] == "" || parts[1] == "" {
		return c, errors.New("expected host:port[:login:pass]")
	}
	c.Addr = parts[0] + ":" + parts[1]
	if len(parts) >= 3 {
		c.User = parts[2]
	}
	if len(parts) >= 4 {
		c.Password = parts[3]
	}
	return c, nil
}

// Dial opens a tunnel through the upstream proxy to dstIP:dstPort and returns
// the connected proxy socket. It preserves the legacy IP-only behavior.
func (c Config) Dial(dstIP string, dstPort uint16) (net.Conn, error) {
	return c.DialTarget(dstIP, dstIP, dstPort)
}

// DialTarget opens a tunnel using host when the upstream supports DNS names,
// while retaining dstIP as the fallback for proxies that need an address.
func (c Config) DialTarget(host, dstIP string, dstPort uint16) (net.Conn, error) {
	conn, err := net.DialTimeout("tcp", c.Addr, 10*time.Second)
	if err != nil {
		return nil, fmt.Errorf("connect proxy %s: %w", c.Addr, err)
	}
	conn.SetDeadline(time.Now().Add(15 * time.Second))
	br := bufio.NewReader(conn)
	if c.Kind == SOCKS5 {
		err = c.handshakeSOCKS5(conn, br, host, dstIP, dstPort)
	} else {
		err = c.handshakeHTTP(conn, br, host, dstIP, dstPort)
	}
	if err != nil {
		conn.Close()
		return nil, err
	}
	conn.SetDeadline(time.Time{})
	// If the proxy sent early payload it now sits in br; keep it.
	if br.Buffered() > 0 {
		pending := make([]byte, br.Buffered())
		io.ReadFull(br, pending)
		return &prefixConn{Conn: conn, pending: pending}, nil
	}
	return conn, nil
}

// prefixConn replays buffered bytes read during the handshake before the raw
// socket stream.
type prefixConn struct {
	net.Conn
	pending []byte
}

func (p *prefixConn) Read(b []byte) (int, error) {
	if len(p.pending) > 0 {
		n := copy(b, p.pending)
		p.pending = p.pending[n:]
		return n, nil
	}
	return p.Conn.Read(b)
}

func (c Config) handshakeSOCKS5(conn net.Conn, br *bufio.Reader, host, dstIP string, dstPort uint16) error {
	// Greeting: offer no-auth and, if creds present, username/password.
	if c.User != "" {
		if _, err := conn.Write([]byte{0x05, 0x02, 0x00, 0x02}); err != nil {
			return err
		}
	} else {
		if _, err := conn.Write([]byte{0x05, 0x01, 0x00}); err != nil {
			return err
		}
	}
	reply := make([]byte, 2)
	if _, err := readFull(br, reply); err != nil {
		return err
	}
	if reply[0] != 0x05 {
		return fmt.Errorf("socks5: bad version 0x%02x", reply[0])
	}
	switch reply[1] {
	case 0x00: // no auth
	case 0x02: // username/password (RFC 1929)
		up := []byte{0x01}
		up = append(up, byte(len(c.User)))
		up = append(up, c.User...)
		up = append(up, byte(len(c.Password)))
		up = append(up, c.Password...)
		if _, err := conn.Write(up); err != nil {
			return err
		}
		ar := make([]byte, 2)
		if _, err := readFull(br, ar); err != nil {
			return err
		}
		if ar[1] != 0x00 {
			return errors.New("socks5: authentication failed")
		}
	default:
		return fmt.Errorf("socks5: unsupported auth method 0x%02x", reply[1])
	}
	var req []byte
	if ip := net.ParseIP(host).To4(); ip != nil {
		req = []byte{0x05, 0x01, 0x00, 0x01}
		req = append(req, ip...)
	} else if len(host) <= 255 && host != "" {
		req = []byte{0x05, 0x01, 0x00, 0x03, byte(len(host))}
		req = append(req, host...)
	} else if ip := net.ParseIP(dstIP).To4(); ip != nil {
		req = []byte{0x05, 0x01, 0x00, 0x01}
		req = append(req, ip...)
	} else {
		return fmt.Errorf("socks5: bad target %q", host)
	}
	var pb [2]byte
	binary.BigEndian.PutUint16(pb[:], dstPort)
	req = append(req, pb[:]...)
	if _, err := conn.Write(req); err != nil {
		return err
	}
	// Reply: VER REP RSV ATYP BND.ADDR BND.PORT
	head := make([]byte, 4)
	if _, err := readFull(br, head); err != nil {
		return err
	}
	if head[1] != 0x00 {
		return fmt.Errorf("socks5: connect rejected (code %d)", head[1])
	}
	var skip int
	switch head[3] {
	case 0x01:
		skip = 4
	case 0x04:
		skip = 16
	case 0x03:
		l := make([]byte, 1)
		if _, err := readFull(br, l); err != nil {
			return err
		}
		skip = int(l[0])
	default:
		return fmt.Errorf("socks5: bad bind atyp %d", head[3])
	}
	if _, err := readFull(br, make([]byte, skip+2)); err != nil {
		return err
	}
	return nil
}

func (c Config) handshakeHTTP(conn net.Conn, br *bufio.Reader, host, dstIP string, dstPort uint16) error {
	targetHost := host
	if targetHost == "" {
		targetHost = dstIP
	}
	target := net.JoinHostPort(targetHost, strconv.Itoa(int(dstPort)))
	var sb strings.Builder
	fmt.Fprintf(&sb, "CONNECT %s HTTP/1.1\r\nHost: %s\r\n", target, target)
	if c.User != "" {
		token := basicAuth(c.User, c.Password)
		fmt.Fprintf(&sb, "Proxy-Authorization: Basic %s\r\n", token)
	}
	sb.WriteString("Proxy-Connection: Keep-Alive\r\n\r\n")
	if _, err := conn.Write([]byte(sb.String())); err != nil {
		return err
	}
	status, err := br.ReadString('\n')
	if err != nil {
		return err
	}
	fields := strings.SplitN(strings.TrimSpace(status), " ", 3)
	if len(fields) < 2 || !strings.HasPrefix(fields[1], "2") {
		return fmt.Errorf("http connect failed: %s", strings.TrimSpace(status))
	}
	// Consume the rest of the headers up to the blank line.
	for {
		line, err := br.ReadString('\n')
		if err != nil {
			return err
		}
		if strings.TrimSpace(line) == "" {
			break
		}
	}
	return nil
}

func basicAuth(user, pass string) string {
	const tbl = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
	src := []byte(user + ":" + pass)
	var out strings.Builder
	for i := 0; i < len(src); i += 3 {
		var b [3]byte
		n := copy(b[:], src[i:])
		out.WriteByte(tbl[b[0]>>2])
		out.WriteByte(tbl[(b[0]&0x03)<<4|b[1]>>4])
		if n > 1 {
			out.WriteByte(tbl[(b[1]&0x0f)<<2|b[2]>>6])
		} else {
			out.WriteByte('=')
		}
		if n > 2 {
			out.WriteByte(tbl[b[2]&0x3f])
		} else {
			out.WriteByte('=')
		}
	}
	return out.String()
}

func readFull(br *bufio.Reader, p []byte) (int, error) {
	total := 0
	for total < len(p) {
		n, err := br.Read(p[total:])
		total += n
		if err != nil {
			return total, err
		}
	}
	return total, nil
}
