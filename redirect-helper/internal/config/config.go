// Package config persists the last-used proxy settings between runs.
package config

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
)

// Target is one app to proxy, remembered across runs by name (and full path
// when available) so a restarted process is matched again under its new PID.
type Target struct {
	Name string `json:"name"`
	Path string `json:"path"`
	PID  uint32 `json:"pid,omitempty"`
}

// Config is what we remember across runs.
type Config struct {
	Type    string   `json:"type"`  // "socks5" or "http"
	Proxy   string   `json:"proxy"` // persisted address only: host:port
	Targets []Target `json:"targets"`
}

func path() (string, error) {
	dir, err := os.UserConfigDir()
	if err != nil {
		return "", err
	}
	dir = filepath.Join(dir, "hermes-egress-proxy")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return "", err
	}
	return filepath.Join(dir, "config.json"), nil
}

// Load reads the saved config, or returns defaults if none exists.
func Load() Config {
	c := Config{Type: "socks5"}
	p, err := path()
	if err != nil {
		return c
	}
	data, err := os.ReadFile(p)
	if err != nil {
		return c
	}
	_ = json.Unmarshal(data, &c)
	if c.Type == "" {
		c.Type = "socks5"
	}
	if address, ok := addressOnly(c.Proxy); ok && address != c.Proxy {
		c.Proxy = address
		_ = Save(c)
	}
	return c
}

func addressOnly(value string) (string, bool) {
	parts := strings.SplitN(strings.TrimSpace(value), ":", 4)
	if len(parts) < 2 || parts[0] == "" || parts[1] == "" {
		return value, false
	}
	return parts[0] + ":" + parts[1], true
}

// Save writes the config to disk (best effort).
func Save(c Config) error {
	p, err := path()
	if err != nil {
		return err
	}
	if address, ok := addressOnly(c.Proxy); ok {
		c.Proxy = address
	}
	data, err := json.MarshalIndent(c, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(p, data, 0o644)
}
