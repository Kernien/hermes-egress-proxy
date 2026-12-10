// Package wd is a minimal, CGO-free binding to WinDivert.dll loaded at runtime.
//
// We do not link against WinDivert.lib. Instead WinDivert.dll (which must sit
// next to the executable) is loaded lazily and the handful of functions we need
// are resolved by name. This keeps the whole project pure-Go and trivially
// cross-compilable from a Go container.
package wd

import (
	"encoding/binary"
	"fmt"
	"os"
	"path/filepath"
	"syscall"
	"unsafe"

	"golang.org/x/sys/windows"
)

// Layers.
const (
	LayerNetwork = 0
	LayerSocket  = 3
)

// Open flags.
const (
	FlagSniff    = 0x0001
	FlagDrop     = 0x0002
	FlagRecvOnly = 0x0004
	FlagSendOnly = 0x0008
	FlagNoInstall = 0x0010
)

// Socket-layer events.
const (
	EventSocketConnect = 4
	EventSocketClose   = 7
)

// invalidHandle mirrors INVALID_HANDLE_VALUE.
const invalidHandle = ^uintptr(0)

var (
	dll *windows.LazyDLL

	pOpen           *windows.LazyProc
	pRecv           *windows.LazyProc
	pSend           *windows.LazyProc
	pClose          *windows.LazyProc
	pShutdown       *windows.LazyProc
	pCalcChecksums  *windows.LazyProc
)

// Load resolves WinDivert.dll from the executable's directory (falling back to
// the standard search path). Call once before Open.
func Load() error {
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	local := filepath.Join(filepath.Dir(exe), "WinDivert.dll")
	name := "WinDivert.dll"
	if _, statErr := os.Stat(local); statErr == nil {
		name = local
	}
	dll = windows.NewLazyDLL(name)
	if err := dll.Load(); err != nil {
		return fmt.Errorf("load WinDivert.dll: %w", err)
	}
	pOpen = dll.NewProc("WinDivertOpen")
	pRecv = dll.NewProc("WinDivertRecv")
	pSend = dll.NewProc("WinDivertSend")
	pClose = dll.NewProc("WinDivertClose")
	pShutdown = dll.NewProc("WinDivertShutdown")
	pCalcChecksums = dll.NewProc("WinDivertHelperCalcChecksums")
	return nil
}

// Handle is an open WinDivert handle.
type Handle struct{ h uintptr }

// Open opens a WinDivert handle for the given filter/layer/priority/flags.
func Open(filter string, layer int, priority int16, flags uint64) (*Handle, error) {
	fb, err := windows.BytePtrFromString(filter)
	if err != nil {
		return nil, err
	}
	r, _, e := pOpen.Call(
		uintptr(unsafe.Pointer(fb)),
		uintptr(layer),
		uintptr(priority),
		uintptr(flags),
	)
	if r == invalidHandle {
		return nil, fmt.Errorf("WinDivertOpen(%q) failed: %w", filter, e)
	}
	return &Handle{h: r}, nil
}

// Recv blocks for the next matching packet. buf receives packet bytes; addr
// receives metadata. Returns the number of packet bytes read.
func (h *Handle) Recv(buf []byte, addr *Address) (int, error) {
	var n uint32
	var pkt unsafe.Pointer
	if len(buf) > 0 {
		pkt = unsafe.Pointer(&buf[0])
	}
	r, _, e := pRecv.Call(
		h.h,
		uintptr(pkt),
		uintptr(len(buf)),
		uintptr(unsafe.Pointer(&n)),
		uintptr(unsafe.Pointer(addr)),
	)
	if r == 0 {
		return 0, e
	}
	return int(n), nil
}

// Send (re)injects a packet described by addr.
func (h *Handle) Send(buf []byte, addr *Address) error {
	var n uint32
	var pkt unsafe.Pointer
	if len(buf) > 0 {
		pkt = unsafe.Pointer(&buf[0])
	}
	r, _, e := pSend.Call(
		h.h,
		uintptr(pkt),
		uintptr(len(buf)),
		uintptr(unsafe.Pointer(&n)),
		uintptr(unsafe.Pointer(addr)),
	)
	if r == 0 {
		return e
	}
	return nil
}

// CalcChecksums recomputes IP/TCP/UDP checksums in-place for a packet.
func CalcChecksums(buf []byte, addr *Address) {
	var pkt unsafe.Pointer
	if len(buf) > 0 {
		pkt = unsafe.Pointer(&buf[0])
	}
	pCalcChecksums.Call(
		uintptr(pkt),
		uintptr(len(buf)),
		uintptr(unsafe.Pointer(addr)),
		0,
	)
}

// Shutdown stops the handle's queue (how: 0=both, 1=recv, 2=send).
func (h *Handle) Shutdown(how int) error {
	r, _, e := pShutdown.Call(h.h, uintptr(how))
	if r == 0 {
		return e
	}
	return nil
}

// Close closes the handle.
func (h *Handle) Close() error {
	r, _, e := pClose.Call(h.h)
	if r == 0 {
		return e
	}
	return nil
}

// Address mirrors WINDIVERT_ADDRESS (80 bytes): an 8-byte timestamp, a 32-bit
// packed flags word, a reserved word, and a 64-byte layer-specific union.
type Address struct {
	Timestamp int64
	Flags     uint32
	Reserved2 uint32
	Union     [64]byte
}

// Flag bit positions inside Flags (after the 8-bit Layer and 8-bit Event).
const (
	bitSniffed = 16
	bitOutbound = 17
	bitLoopback = 18
	bitImpostor = 19
	bitIPv6     = 20
)

func (a *Address) Layer() uint8 { return uint8(a.Flags & 0xFF) }
func (a *Address) Event() uint8 { return uint8((a.Flags >> 8) & 0xFF) }

func (a *Address) bit(pos uint) bool { return (a.Flags>>pos)&1 == 1 }
func (a *Address) setBit(pos uint, v bool) {
	if v {
		a.Flags |= 1 << pos
	} else {
		a.Flags &^= 1 << pos
	}
}

func (a *Address) Outbound() bool     { return a.bit(bitOutbound) }
func (a *Address) SetOutbound(v bool) { a.setBit(bitOutbound, v) }
func (a *Address) Loopback() bool     { return a.bit(bitLoopback) }
func (a *Address) SetLoopback(v bool) { a.setBit(bitLoopback, v) }
func (a *Address) Impostor() bool     { return a.bit(bitImpostor) }
func (a *Address) IPv6() bool         { return a.bit(bitIPv6) }

// --- SOCKET-layer union accessors (WINDIVERT_DATA_SOCKET) ---
// Layout within Union: EndpointId(0..8) ParentEndpointId(8..16)
// ProcessId(16..20) LocalAddr[4](20..36) RemoteAddr[4](36..52)
// LocalPort(52..54) RemotePort(54..56) Protocol(56). Ports are host order.

// --- NETWORK-layer union accessors (WINDIVERT_DATA_NETWORK) ---
// IfIdx(0..4) SubIfIdx(4..8). Needed to inject a return packet inbound on the
// same interface the original outbound packet used.

func (a *Address) NetIfIdx() uint32     { return binary.LittleEndian.Uint32(a.Union[0:4]) }
func (a *Address) NetSubIfIdx() uint32  { return binary.LittleEndian.Uint32(a.Union[4:8]) }
func (a *Address) SetNetIfIdx(v uint32) { binary.LittleEndian.PutUint32(a.Union[0:4], v) }
func (a *Address) SetNetSubIfIdx(v uint32) {
	binary.LittleEndian.PutUint32(a.Union[4:8], v)
}

func (a *Address) SockProcessID() uint32 { return binary.LittleEndian.Uint32(a.Union[16:20]) }
func (a *Address) SockLocalPort() uint16 { return binary.LittleEndian.Uint16(a.Union[52:54]) }
func (a *Address) SockRemotePort() uint16 { return binary.LittleEndian.Uint16(a.Union[54:56]) }
func (a *Address) SockProtocol() uint8   { return a.Union[56] }

// SyscallErr wraps a raw errno for callers that want to test for it.
func SyscallErr(e error) syscall.Errno {
	if en, ok := e.(syscall.Errno); ok {
		return en
	}
	return 0
}
