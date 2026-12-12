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

## Route classification matrix

| Route / surface | Classification | Evidence / boundary |
| --- | --- | --- |
| Registered `chat_completions` & `codex_responses` provider clients (`build_client_kwargs_extras`) | `E2E-verified` (socket recorder) | Verified via offline local HTTP proxy recorder (`tests/test_proxy_recorder_e2e.py`): two-profile isolation, retry retention, proxy outage fail-closed, ambient `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY` ignored (`trust_env=False`). |
| Unverified or stale `http_client` passed through `super().build_client_kwargs_extras()` | `hook-covered` | Rejected by `is_bound_proxy_client()` (`ValueError`), accepting only plugin-constructed clients matching active profile ID, normalized proxy URL, and `trust_env=False`. |
| Local loopback endpoints (`lmstudio`, `localhost`, `127.0.0.1`, `::1`) | `hook-covered` | Intentionally bypassed so local models keep working when proxy mode is enabled. |
| Dashboard `/status`, `/proxies`, `/proxies/select`, `/proxies/disable` | `E2E-verified` | Live Gateway ticket tests + unit tests verify `saved` vs `applied` vs `restart_required`, backend helper stop on disable, and profile/credential preservation. |
| Optional Windows `hermes-redirect` helper (`IPv4/TCP`, Hermes process tree) | `E2E-verified` (Windows) | Verified via GitHub build provenance attestation, SHA-256 pinning, and native Hermes ticket lifecycle tests. |
| Native `anthropic_messages` (`anthropic`, `minimax`, `commandcode-anthropic`) and `bedrock_converse` | `unsupported/unverified` (provider transport) | Core SDK constructors do not consult `ProviderProfile.build_client_kwargs_extras()` (tracked upstream in `NousResearch/hermes-agent#168736`). On Windows, `IPv4/TCP` traffic can be routed via the optional helper. |
| Auxiliary / raw HTTP clients, OAuth refresh / device-login, WebSocket, IPv6, UDP/QUIC, external CLIs | `unsupported/unverified` | Not controlled by `ProviderProfile.build_client_kwargs_extras()`; not claimed as covered. |

## Core fail-closed limitation (upstream blocker)

In Hermes core (`agent/agent_runtime_helpers.py`, `create_openai_client()`), calls to `profile.build_client_kwargs_extras()` are wrapped in `try ... except Exception` and merged via `client_kwargs.setdefault(key, value)`. As a result:

1. An exception raised by `build_client_kwargs_extras()` (for example when rejecting a stale/direct `http_client` or unverified `fallback_providers`) is currently caught and logged by Hermes core rather than aborting client creation.
2. A pre-populated `client_kwargs["http_client"]` from before the hook runs cannot be overridden by the plugin.

This is a core runtime boundary that cannot be patched from a catalog plugin without violating Rule 9 (*No runtime overrides of Hermes core*), and is tracked upstream in `NousResearch/hermes-agent#168736`.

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
