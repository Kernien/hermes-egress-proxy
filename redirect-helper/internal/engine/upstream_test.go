package engine

import (
	"testing"

	"hermes-egress-proxy/redirect-helper/internal/proxy"
)

func TestIsUpstreamDestination(t *testing.T) {
	engine := New(proxy.Config{Addr: "127.0.0.1:11743"}, nil, nil)
	engine.upstreamIPs[0x7f000001] = true
	engine.upstreamPort = 11743
	if !engine.isUpstreamDestination(0x7f000001, 11743) {
		t.Fatal("configured upstream destination was not recognized")
	}
	if engine.isUpstreamDestination(0x7f000001, 443) {
		t.Fatal("different port was treated as upstream")
	}
	if engine.isUpstreamDestination(0x08080808, 11743) {
		t.Fatal("different address was treated as upstream")
	}
}
