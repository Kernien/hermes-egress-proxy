# Hermes redirect helper

Optional Windows process-level protection for Hermes Egress Proxy. It redirects
IPv4/TCP connections from Hermes, Desktop, the gateway, and explicitly approved
descendants through the configured HTTP or SOCKS5 proxy. It does not change the
Windows system proxy and does not provide universal traffic coverage.

Прокси для процессов Hermes под Windows: IPv4/TCP-трафик выбранного дерева
процессов прозрачно направляется через настроенный прокси.

## Features

- Receives an explicit PID-scoped target set from the plugin's authenticated
  loopback broker; approved descendants are included by the engine.
- Supports SOCKS5 authentication and HTTP CONNECT upstreams without placing
  credentials on the command line or in persisted address configuration.
- Reports lifecycle events (`starting`, `active`, `degraded`, `error`) without
  emitting credentials or credential-bearing URLs.
- Keeps the redirect installed after an upstream failure; only an explicit user
  action stops the helper.

## Distribution

The helper is downloaded as a pinned release artifact by the Hermes plugin,
verified before use, and started only after an explicit user action and UAC
approval. `hermes-redirect.exe`, the WinDivert runtime, and their checksums are
published together in the release archive.

## How it works

```
Target process ──TCP──▶ [WinDivert] ──redirect by PID──▶ 127.0.0.1 relay
                                                              │
                                          original dst from NAT table
                                                              ▼
                                         SOCKS5 / HTTP CONNECT ──▶ internet
```

- A NETWORK-layer WinDivert handle captures outbound TCP. The owning process of
  each new connection is resolved synchronously via the OS TCP table, so there is
  no race. Packets from target processes are NAT'd to a local relay; replies are
  rewritten to look like they came from the real server and injected inbound.
- The relay looks up the original destination, dials it through the upstream
  proxy, and splices the streams.

## Build

Releases are built automatically by GitHub Actions on every `v*` tag. To build
locally you only need Docker:

```powershell
.\build\build.ps1
```

This cross-compiles the helper executables and downloads the pinned
WinDivert 2.2.2 x64 runtime. The PowerShell fetch step verifies the official
archive SHA-256, the individual DLL/SYS hashes, and Authenticode signatures
before copying the runtime beside the executables; the signed kernel driver is
the Authenticode-checked component. WinDivert is not committed
to this repository.

The pinned values are kept in `build/fetch-windivert.ps1`. Windows Defender may
quarantine or hold the official archive because it contains a kernel packet
driver; the build must fail in that case rather than bypassing Defender or
shipping an unverified binary.

## Limitations

- IPv4 + TCP only. UDP/QUIC and IPv6 are not redirected — in browsers/Electron
  apps disable HTTP/3 if you need everything to go through the proxy.
- Headless launches may pass a root `pid` in each target; the engine then includes
  only that PID and its descendants. This is preferred to matching a generic
  executable name such as `python.exe`.
- Requires Administrator (kernel driver).
- Antivirus may flag WinDivert; that is normal for a packet-intercept driver.

## Layout

```
`cmd/hermes-redirect/` Hermes plugin adapter
internal/wd/      WinDivert.dll binding (lazy DLL, no CGo)
internal/procs/   process list, TCP owner table, descendants
internal/proxy/   SOCKS5 + HTTP CONNECT clients
internal/engine/  capture, NAT, relay
internal/config/  address-only helper configuration
build/            Dockerfile, runtime fetch, build script
```

## License

[MIT](LICENSE) © Stanislav.

This project uses [WinDivert](https://github.com/basil00/WinDivert) by Basil, a
separately-licensed component (LGPLv3 / dual-licensed). WinDivert binaries are
downloaded at build time and bundled in release archives under their own
license; they are not part of this repository.

## Hermes headless adapter

`cmd/hermes-redirect` is the first Hermes-specific adapter. It reads one JSON
launch object from stdin, or receives it over a one-time loopback broker using
`--config-endpoint` and `--config-token`. The latter mode is intended for the
future UAC launcher: proxy credentials are sent over the authenticated local
connection and are not exposed in the command line. The helper emits JSON
lifecycle events without credentials and then runs the same per-process engine
until SIGINT or SIGTERM.

The adapter is connected to the optional plugin-scoped gateway API, which owns
profile selection, the authenticated loopback broker, explicit UAC launch, and
safe lifecycle status. The release manifest binds the archive and executable
hashes; an Authenticode signer may additionally be required by the manifest.
The plugin reports `active` only for a successfully started redirect engine and
continues to expose the hard coverage boundary; this is not a claim of universal
traffic protection.

The first live acceptance test now passes for an unmodified IPv4/TCP HTTPS
client that ignores proxy environment variables: the PID-scoped target exits
through the configured proxy country, while an otherwise identical non-target
process exits directly. TLS SNI is inspected and sent to the SOCKS5/HTTP proxy
as a hostname because this proxy rejects raw IP CONNECT requests. This proves
only the tested IPv4/TCP HTTPS path; it does not prove IPv6, UDP/QUIC, WebSocket,
OAuth refresh, or every Hermes child process.
