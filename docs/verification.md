# Verification and support boundary

## Verified

The project has been verified as an optional Hermes plugin with two independent runtime surfaces:

- provider transport for the supported native Codex and Gemini paths;
- an optional Windows redirect helper with an authenticated loopback launch broker.

The helper lifecycle has been exercised through the native Hermes ticket path, including:

- active status;
- control-connection loss;
- degraded status without automatic disable;
- explicit restart and recovery to active;
- fail-safe status mapping (`provider` until the helper is actually active).

The helper's Go test suite covers configuration credential sanitization, process descendant expansion,
upstream self-redirect exclusion, target-name normalization, lifecycle failures, and error redaction.
The Python plugin suite covers profile isolation, provider URL/credential binding, fallback rejection,
fail-closed provider clients, helper lifecycle, and status semantics.

## Scope

The helper's tested network boundary is IPv4/TCP. A successful proxy probe proves reachability of the
configured proxy; it does not prove that every Hermes network operation uses the proxy.

The following are not claimed without a dedicated end-to-end test:

- IPv6;
- UDP/QUIC;
- WebSocket;
- OAuth refresh or device-login traffic;
- external CLI processes;
- independent SDK transports;
- every possible Hermes child-process route.

## Security invariants

- Proxy credentials never belong in the profile config, proxy URL, command line, status response, or logs.
- Provider proxy-only mode rejects unverified fallback routes and fails closed on proxy failure.
- Losing the helper control connection changes status to degraded; it does not silently disable the feature.
- The helper is process-scoped and is not a system-wide Windows proxy or VPN.
- Helper release packages must pin and checksum their WinDivert runtime.

## Release checks

Run from the repository root:

```bash
PYTHONPATH=. python -W error::ResourceWarning -m unittest discover -s tests -v
node --check desktop/plugin.js
hermes plugins validate .
```

Run from `redirect-helper/`:

```bash
go test ./...
go vet ./...
go build ./cmd/hermes-redirect
```
