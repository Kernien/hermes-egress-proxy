package config

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestSaveStripsCredentials(t *testing.T) {
	t.Setenv("APPDATA", t.TempDir())
	if err := Save(Config{Type: "socks5", Proxy: "proxy.example:11743:user:secret"}); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(filepath.Join(os.Getenv("APPDATA"), "hermes-egress-proxy", "config.json"))
	if err != nil {
		t.Fatal(err)
	}
	text := string(data)
	if !strings.Contains(text, "proxy.example:11743") {
		t.Fatalf("saved config omitted proxy address: %s", text)
	}
	if strings.Contains(text, "user") || strings.Contains(text, "secret") {
		t.Fatalf("saved config contains credentials: %s", text)
	}
}

func TestLoadRewritesLegacyCredentials(t *testing.T) {
	appData := t.TempDir()
	t.Setenv("APPDATA", appData)
	configDir := filepath.Join(appData, "hermes-egress-proxy")
	if err := os.MkdirAll(configDir, 0o755); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(configDir, "config.json")
	legacy := `{"type":"socks5","proxy":"proxy.example:11743:user:secret","targets":[]}`
	if err := os.WriteFile(path, []byte(legacy), 0o600); err != nil {
		t.Fatal(err)
	}
	loaded := Load()
	if loaded.Proxy != "proxy.example:11743" {
		t.Fatalf("Load().Proxy = %q, want address only", loaded.Proxy)
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	text := string(data)
	if strings.Contains(text, "user") || strings.Contains(text, "secret") {
		t.Fatalf("rewritten config contains credentials: %s", text)
	}
}

func TestAddressOnly(t *testing.T) {
	tests := []struct {
		name  string
		input string
		want  string
		ok    bool
	}{
		{name: "address", input: "proxy.example:11743", want: "proxy.example:11743", ok: true},
		{name: "legacy credentials", input: "proxy.example:11743:user:secret", want: "proxy.example:11743", ok: true},
		{name: "empty", input: "", want: "", ok: false},
		{name: "missing port", input: "proxy.example", want: "proxy.example", ok: false},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			got, ok := addressOnly(test.input)
			if got != test.want || ok != test.ok {
				t.Fatalf("addressOnly(%q) = (%q, %v), want (%q, %v)", test.input, got, ok, test.want, test.ok)
			}
		})
	}
}
