package procs

import (
	"encoding/binary"
	"unsafe"

	"golang.org/x/sys/windows"
)

var (
	modIPHlp             = windows.NewLazyDLL("iphlpapi.dll")
	procGetExtTcpTable   = modIPHlp.NewProc("GetExtendedTcpTable")
)

const (
	afInet             = 2 // AF_INET
	tcpTableOwnerPidAll = 5 // TCP_TABLE_OWNER_PID_ALL
	rowSize            = 24 // sizeof(MIB_TCPROW_OWNER_PID)
)

// TCPTable returns a map of local TCP port (host byte order) -> owning PID for
// all IPv4 connections, including SYN_SENT. This is how we attribute an
// outbound packet to a process without racing against socket events.
func TCPTable() map[uint16]uint32 {
	var size uint32
	// First call sizes the buffer.
	procGetExtTcpTable.Call(0, uintptr(unsafe.Pointer(&size)), 0,
		afInet, tcpTableOwnerPidAll, 0)
	if size == 0 {
		return map[uint16]uint32{}
	}
	buf := make([]byte, size)
	r, _, _ := procGetExtTcpTable.Call(
		uintptr(unsafe.Pointer(&buf[0])),
		uintptr(unsafe.Pointer(&size)), 0,
		afInet, tcpTableOwnerPidAll, 0)
	if r != 0 || len(buf) < 4 {
		return map[uint16]uint32{}
	}
	n := binary.LittleEndian.Uint32(buf[0:4])
	m := make(map[uint16]uint32, n)
	off := 4
	for i := 0; i < int(n); i++ {
		if off+rowSize > len(buf) {
			break
		}
		row := buf[off : off+rowSize]
		// dwState[0:4] dwLocalAddr[4:8] dwLocalPort[8:12] dwRemoteAddr[12:16]
		// dwRemotePort[16:20] dwOwningPid[20:24]. Port is network order in the
		// low two bytes -> BigEndian read gives host order.
		port := binary.BigEndian.Uint16(row[8:10])
		pid := binary.LittleEndian.Uint32(row[20:24])
		if port != 0 {
			m[port] = pid
		}
		off += rowSize
	}
	return m
}
