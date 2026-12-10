package proxy

import (
	"strings"
	"testing"
)

func TestDialErrorDoesNotExposeCredentials(t *testing.T) {
	const secret = "proxy-secret-value"
	cfg := Config{Kind: SOCKS5, Addr: "127.0.0.1:1", User: "proxy-user", Password: secret}
	_, err := cfg.Dial("127.0.0.1", 443)
	if err == nil {
		t.Fatal("Dial() unexpectedly succeeded")
	}
	if strings.Contains(err.Error(), secret) || strings.Contains(err.Error(), cfg.User) {
		t.Fatalf("Dial() error exposed credentials: %q", err)
	}
}
