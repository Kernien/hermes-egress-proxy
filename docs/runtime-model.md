# Runtime model

Hermes Egress Proxy is one optional plugin with two explicit capabilities.

## Provider transport

The provider capability builds proxy-bound `httpx` clients (`trust_env=False`) for registered
`chat_completions` and `codex_responses` Hermes provider profiles (bypassing local loopback
endpoints). At the plugin hook level, it rejects unverified/stale `http_client` instances and
unverified fallback providers; strict runtime fail-closed enforcement depends on Hermes core
propagating hook rejections (`NousResearch/hermes-agent#168736`).

## Windows helper

The helper is an optional privileged process. It receives a one-time authenticated launch payload
from the plugin over loopback and redirects only the configured Hermes process tree. It is released
as `hermes-redirect.exe` together with the pinned WinDivert runtime.

The helper is not a second Hermes plugin, a system proxy, or a VPN. The plugin owns profile selection,
credentials, lifecycle state, and the Desktop UI; the helper owns the Windows IPv4/TCP redirect engine.

## Status semantics

| Provider | Helper | Meaning |
|---|---|---|
| disabled | inactive | No proxy capability is enabled |
| reachable | inactive | Provider transport is available; helper is not enabled |
| reachable | starting | Helper start is in progress; provider-only protection is claimed |
| reachable | active | Provider and declared helper scope are active |
| unreachable | degraded/error | The feature remains enabled and fails model operations closed |

`active` is deliberately narrower than “all traffic protected”.
