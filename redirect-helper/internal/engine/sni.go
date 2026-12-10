package engine

import (
	"bufio"
	"encoding/binary"
	"net"
	"time"
)

// bufferedConn preserves bytes read while inspecting a TLS ClientHello.
type bufferedConn struct {
	net.Conn
	reader *bufio.Reader
}

func (c *bufferedConn) Read(p []byte) (int, error) { return c.reader.Read(p) }

func (c *bufferedConn) CloseWrite() error {
	if tcp, ok := c.Conn.(*net.TCPConn); ok {
		return tcp.CloseWrite()
	}
	return nil
}

// inspectTLSClientHello peeks at the first TLS record without consuming it.
// The SNI hostname lets SOCKS5/HTTP CONNECT proxies resolve the destination
// remotely instead of being forced to connect to the intercepted IP address.
func inspectTLSClientHello(conn net.Conn) (net.Conn, string) {
	reader := bufio.NewReader(conn)
	_ = conn.SetReadDeadline(time.Now().Add(2 * time.Second))
	host := tlsServerName(reader)
	_ = conn.SetReadDeadline(time.Time{})
	return &bufferedConn{Conn: conn, reader: reader}, host
}

func tlsServerName(reader *bufio.Reader) string {
	header, err := reader.Peek(5)
	if err != nil || header[0] != 0x16 {
		return ""
	}
	recordLen := int(binary.BigEndian.Uint16(header[3:5]))
	if recordLen < 4 || recordLen > 65535 {
		return ""
	}
	record, err := reader.Peek(5 + recordLen)
	if err != nil {
		return ""
	}
	handshake := record[5:]
	if handshake[0] != 0x01 || len(handshake) < 4 {
		return ""
	}
	bodyLen := int(handshake[1])<<16 | int(handshake[2])<<8 | int(handshake[3])
	if bodyLen > len(handshake)-4 {
		return ""
	}
	body := handshake[4 : 4+bodyLen]
	offset := 2 + 32
	if len(body) < offset+1 {
		return ""
	}
	sessionLen := int(body[offset])
	offset++
	if len(body) < offset+sessionLen+2 {
		return ""
	}
	offset += sessionLen
	cipherLen := int(binary.BigEndian.Uint16(body[offset : offset+2]))
	offset += 2
	if len(body) < offset+cipherLen+1 {
		return ""
	}
	offset += cipherLen
	compressionLen := int(body[offset])
	offset++
	if len(body) < offset+compressionLen+2 {
		return ""
	}
	offset += compressionLen
	extensionsLen := int(binary.BigEndian.Uint16(body[offset : offset+2]))
	offset += 2
	if len(body) < offset+extensionsLen {
		return ""
	}
	end := offset + extensionsLen
	for offset+4 <= end {
		extensionType := binary.BigEndian.Uint16(body[offset : offset+2])
		extensionLen := int(binary.BigEndian.Uint16(body[offset+2 : offset+4]))
		offset += 4
		if offset+extensionLen > end {
			return ""
		}
		if extensionType == 0 && extensionLen >= 5 {
			list := body[offset : offset+extensionLen]
			nameLen := int(binary.BigEndian.Uint16(list[3:5]))
			if list[0] == 0 && nameLen > 0 && 5+nameLen <= len(list) {
				return string(list[5 : 5+nameLen])
			}
		}
		offset += extensionLen
	}
	return ""
}
