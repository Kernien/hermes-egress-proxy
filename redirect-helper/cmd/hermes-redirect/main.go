// Command hermes-redirect runs the headless per-process redirect engine.
//
// The parent process supplies one JSON configuration object on stdin. Proxy
// credentials never appear in the command line. The process remains alive
// until SIGINT/SIGTERM and emits only non-secret lifecycle/status lines.
package main

import (
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"os"
	"os/signal"
	"syscall"
	"time"

	"hermes-egress-proxy/redirect-helper/internal/config"
	"hermes-egress-proxy/redirect-helper/internal/engine"
	"hermes-egress-proxy/redirect-helper/internal/proxy"
	"hermes-egress-proxy/redirect-helper/internal/wd"
)

type launchConfig struct {
	Type     string          `json:"type"`
	Addr     string          `json:"addr"`
	User     string          `json:"user"`
	Password string          `json:"password"`
	Targets  []config.Target `json:"targets"`
}

var eventOutput io.Writer = os.Stdout

func main() {
	endpoint := flag.String("config-endpoint", "", "loopback endpoint for the one-time launch configuration")
	token := flag.String("config-token", "", "one-time token for the launch configuration")
	flag.Parse()
	if err := run(*endpoint, *token); err != nil {
		writeEvent("error", err.Error())
		os.Exit(1)
	}
}

func run(endpoint, token string) error {
	var input launchConfig
	var broker net.Conn
	if endpoint != "" || token != "" {
		if endpoint == "" || token == "" {
			return errors.New("config endpoint and token must be supplied together")
		}
		var err error
		broker, err = readLaunchConfig(endpoint, token, &input)
		if err != nil {
			return err
		}
		eventOutput = broker
		defer broker.Close()
	} else if err := json.NewDecoder(io.LimitReader(os.Stdin, 64*1024)).Decode(&input); err != nil {
		return fmt.Errorf("read launch configuration: %w", err)
	}
	if input.Addr == "" {
		return errors.New("proxy address is required")
	}

	upstream, err := proxy.ParseURL(input.Type + "://" + input.Addr)
	if err != nil {
		return fmt.Errorf("parse proxy address: %w", err)
	}
	upstream.User = input.User
	upstream.Password = input.Password
	if len(input.Targets) == 0 {
		return errors.New("at least one target process is required")
	}
	if err := wd.Load(); err != nil {
		return fmt.Errorf("load WinDivert: %w", err)
	}

	redirect := engine.New(upstream, input.Targets, func(format string, args ...any) {
		writeEvent("status", fmt.Sprintf(format, args...))
	})
	if err := redirect.Start(); err != nil {
		return err
	}
	defer redirect.Stop()
	writeEvent("active", "redirect engine active")

	stop := make(chan os.Signal, 1)
	signal.Notify(stop, os.Interrupt, syscall.SIGTERM)
	controlStop := make(chan struct{}, 1)
	if broker != nil {
		go readControl(broker, controlStop)
	}
	select {
	case <-stop:
	case <-controlStop:
	}
	writeEvent("stopping", "redirect engine stopping")
	return nil
}

func readLaunchConfig(endpoint, token string, input *launchConfig) (net.Conn, error) {
	conn, err := net.DialTimeout("tcp", endpoint, 10*time.Second)
	if err != nil {
		return nil, fmt.Errorf("connect launch broker: %w", err)
	}
	if err := json.NewEncoder(conn).Encode(map[string]string{"token": token}); err != nil {
		conn.Close()
		return nil, fmt.Errorf("authenticate launch broker: %w", err)
	}
	line, err := readLine(conn)
	if err != nil {
		conn.Close()
		return nil, fmt.Errorf("read launch configuration: %w", err)
	}
	if err := json.Unmarshal(line, input); err != nil {
		conn.Close()
		return nil, fmt.Errorf("decode launch configuration: %w", err)
	}
	return conn, nil
}

func readLine(conn net.Conn) ([]byte, error) {
	line := make([]byte, 0, 1024)
	var one [1]byte
	for len(line) < 64*1024 {
		n, err := conn.Read(one[:])
		if err != nil {
			return nil, err
		}
		if n == 1 && one[0] == '\n' {
			return line, nil
		}
		line = append(line, one[0])
	}
	return nil, errors.New("launch configuration line too large")
}

func readControl(conn net.Conn, stop chan<- struct{}) {
	decoder := json.NewDecoder(conn)
	for {
		var command map[string]string
		if err := decoder.Decode(&command); err != nil {
			stop <- struct{}{}
			return
		}
		if command["command"] == "stop" {
			stop <- struct{}{}
			return
		}
	}
}

func writeEvent(kind, message string) {
	_ = json.NewEncoder(eventOutput).Encode(map[string]string{
		"kind":    kind,
		"message": message,
	})
}
