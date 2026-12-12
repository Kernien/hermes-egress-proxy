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

## Evidence categories & route classification matrix

Evidence is tracked separately across four categories: `provider-hook`, `transparent-helper`, `runtime lifecycle`, and `traffic correlation`.

| Route / surface | Classification | Evidence / boundary |
| --- | --- | --- |
| Registered `chat_completions` & `codex_responses` provider hook (`build_client_kwargs_extras`) | `client-construction-verified` / `hook-covered` | `tests/test_proxy_recorder_e2e.py` (socket-level integration test against a local HTTP proxy recorder) verifies that plugin-constructed `httpx.Client` instances route through the configured proxy, ignore ambient `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY` (`trust_env=False`), isolate two profiles, keep retries on the proxy, and fail closed on proxy outage. It does **not** by itself prove full Hermes production `AIAgent` discovery/execution for every provider. |
| Unverified, forged-attribute, closed, or stale `http_client` passed through `super().build_client_kwargs_extras()` | `hook-covered` (plugin-level policy) | Rejected by `is_bound_proxy_client()` (`ValueError`), which checks object identity in a private `WeakKeyDictionary`, `not client.is_closed`, `trust_env=False`, active profile ID, and normalized proxy URL. Note: this verifies origin inside the plugin process only; runtime enforcement still depends on Hermes core (see blocker below). |
| Local loopback endpoints (`lmstudio`, `localhost`, `127.0.0.1`, `::1`) | `hook-covered` | Intentionally bypassed so local models keep working when proxy mode is enabled. |
| Dashboard `/status`, `/proxies`, `/proxies/select`, `/proxies/disable` | `runtime lifecycle` (`live-tested` + unit tests) | Verifies read-back after `save_config()`, honest `saved` vs `applied` vs `restart_required` states (`applied: false` before restart), backend helper stop on disable, and profile/credential preservation. |
| Optional Windows `hermes-redirect` helper (`IPv4/TCP`, Hermes process tree) | `transparent-helper` (`artifact/lifecycle-verified` on Windows) | Verified separately from provider hooks via GitHub build provenance attestation (`actions/attest-build-provenance`), SHA-256 pinning, archive install checks, and native Hermes ticket lifecycle tests. Full traffic correlation (`helper off` vs `helper on` + unrelated process) requires a dedicated manual Windows UAC run. |
| Native `anthropic_messages` (`anthropic`, `minimax`, `commandcode-anthropic`) and `bedrock_converse` | `unsupported/unverified` (provider transport) | Core SDK constructors do not consult `ProviderProfile.build_client_kwargs_extras()` (tracked upstream in `NousResearch/hermes-agent#168736`). On Windows, `IPv4/TCP` traffic can be routed via the optional helper. |
| Auxiliary / raw HTTP clients, OAuth refresh / device-login, WebSocket, IPv6, UDP/QUIC, external CLIs | `unsupported/unverified` | Not controlled by `ProviderProfile.build_client_kwargs_extras()`; not claimed as covered. |

## Provider coverage classification

| Provider group | API mode | Classification | Notes |
| --- | --- | --- | --- |
| `openai-codex`, `gemini` | `codex_responses`, `chat_completions` | `hook-covered` (plus live gateway smoke) | Covered by provider-hook unit tests, socket recorder integration tests, and live Gateway startup validation. |
| Other registered `chat_completions` / `codex_responses` providers (`openrouter`, `deepseek`, `xai`, `alibaba`*, `fireworks`, `deepinfra`, `huggingface`, `kimi-coding`, `qwen-oauth`, `nvidia`, `nous`, `vertex`, `custom`, etc.) | `chat_completions`, `codex_responses` | `registered` / `hook-covered` | Dynamically wrapped via `providers.list_providers()` + `providers.register_provider()`. Shared `api_mode` does not constitute `live-request-verified` proof against each upstream API; any profile class that cannot be safely wrapped is skipped and treated as `unsupported/unverified`. |
| `lmstudio` and loopback `base_url` | `chat_completions` | `bypassed` (intentional) | Local loopback endpoints are excluded from external proxying. |
| `anthropic`, `minimax`, `minimax-cn`, `minimax-oauth`, `commandcode-anthropic`, `bedrock` | `anthropic_messages`, `bedrock_converse` | `unsupported/unverified` (provider transport) | Separate SDK paths outside `build_client_kwargs_extras()`; not claimed as covered by the provider hook. |

## Plugin-level policy vs. Hermes core runtime blocker

It is essential to distinguish three layers:

1. **Plugin-level policy**: the plugin rejects unverified, closed, forged-attribute, or stale `http_client` objects and unverified `fallback_providers`/`fallback_model` inside `build_client_kwargs_extras()`.
2. **Runtime enforcement**: depends on how Hermes core invokes `build_client_kwargs_extras()` and merges its return value.
3. **Strict runtime fail-closed**: **cannot be guaranteed by the plugin alone** on current Hermes releases because `agent/agent_runtime_helpers.py` (`create_openai_client()`) wraps `profile.build_client_kwargs_extras()` in `try ... except Exception` and merges keys via `client_kwargs.setdefault(key, value)`. Consequently, a policy rejection raised by the plugin can be swallowed by core (falling back to a direct client), and a pre-populated `client_kwargs["http_client"]` cannot be replaced.

### Proposed generic Hermes core fix (upstream `NousResearch/hermes-agent#168736`)

- Do **not** import this plugin into Hermes core and do **not** add provider-specific workarounds.
- Propagate explicit policy/security exceptions raised by `ProviderProfile.build_client_kwargs_extras()` instead of swallowing all `Exception` subclasses into a silent direct-client fallback.
- Define an explicit precedence contract for `http_client` when a provider profile supplies a transport client.
- Consult `ProviderProfile.build_client_kwargs_extras()` consistently across both `create_openai_client()` and `build_anthropic_client()`.
- Add sync and async regression tests in Hermes core verifying exception propagation and `http_client` precedence.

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
- Provider proxy-only mode rejects unverified fallback routes and unverified/stale `http_client` instances at the plugin hook level (strict runtime fail-closed enforcement depends on Hermes core propagating hook rejections, `NousResearch/hermes-agent#168736`).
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
