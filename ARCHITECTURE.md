# Hermes Egress Proxy Architecture

Status: approved design

## Decision

Model Proxy is delivered as one optional, unified Hermes plugin. It must work with the official
Hermes Desktop installation and must not require a separately distributed client build.

The package has two independently gated halves:

```text
Hermes plugin package
├── agent/model-provider half
│   ├── reads the profile-scoped proxy address
│   ├── reads credentials from Hermes secret storage
│   └── supplies the proxy-aware HTTP client to the native provider
└── Desktop half
    ├── registers a status-bar indicator through @hermes/plugin-sdk
    ├── calls the plugin-scoped status/probe endpoint
    └── displays availability, exit country, and HTTPS latency
```

The package layout is:

```text
<HERMES_HOME>/plugins/hermes-egress-proxy/
├── plugin.yaml
├── __init__.py
├── desktop/
│   └── plugin.js
└── skills/                    # optional setup/diagnostics material
```

Hermes copies `desktop/plugin.js` to its app-level `desktop-plugins/<id>/` location and loads it
through the documented Desktop Plugin SDK. No source patch, custom Electron build, or separate
client executable is part of the user-facing installation.

## Optional process-level protection

The plugin-only provider hooks cannot intercept every connection made by a native SDK, raw socket,
WebSocket, or child process. The package may therefore include an optional Windows protection helper
that the user enables separately and approves through UAC. This helper is not a replacement Hermes
client and does not change the system-wide network configuration.

Its boundary is the Hermes process tree:

```text
Hermes Desktop / gateway / approved Hermes children
                         │
                         ▼
          per-process transparent redirect
                         │
                         ▼
                   configured proxy
```

The preferred behavior is **redirect, not reject**. A connection made by an SDK that ignores
`HTTPS_PROXY` should keep its original destination from the SDK's point of view, while the helper
redirects its TCP connection through the configured proxy. This avoids breaking libraries merely
because they do not know about Hermes' proxy setting.

The helper must not redirect the proxy's own connection back into itself. It allows only the local
Desktop↔gateway IPC and the configured proxy endpoint outside the local process scope. It reports
`active` only after the process scope and redirect path are installed and the helper handshake is
complete; `active` still means the declared IPv4/TCP process scope, not universal route proof.

If a redirect driver cannot be installed, does not cover a protocol, or cannot safely identify a
Hermes child, the helper reports `degraded`/`error` before strict protection is enabled. It must not
silently fall back to direct traffic. A blocked connection is a last-resort safety result, not the
normal compatibility behavior.

## Enablement and lifecycle

- Installation is inert by default.
- The agent/model-provider half is enabled through the normal plugin capability controls.
- The Desktop half is also opt-in and can be toggled independently.
- Disabling the agent half stops new proxy-aware model transports from being created; it must not
  silently fall back to a direct route when the user has explicitly selected proxy-only mode.
- Disabling the Desktop half removes only the UI contribution; it does not remove the provider
  configuration.
- Re-scan/reload must refresh the Desktop copy after an update.

Once the user enables proxy mode, it is persistent and starts with Hermes. A proxy failure is not
permission to turn the feature off: only an explicit user action may disable the provider half or
change its route.

## Non-negotiable routing invariants

At the plugin hook level, the provider half enforces fail-closed policy (strict runtime enforcement additionally depends on Hermes core propagating hook rejections, tracked in `NousResearch/hermes-agent#168736`):

1. Every hook-covered model client constructed by the plugin is bound to the active profile proxy with `trust_env=False`.
2. Direct connections, ambient `HTTP_PROXY`/`HTTPS_PROXY` settings, alternate emergency routes,
   and silent provider fallbacks are forbidden while proxy mode is enabled.
3. If the proxy cannot connect, the model operation returns an error; it never retries directly.
4. Automatic retries and reconnects may use only the same configured proxy.
5. A lost proxy connection does not disable the plugin, clear its configuration, or switch the
   status to an implicit off state.
6. Only an explicit user action can disable proxy mode or change the proxy address/credentials.
7. When the optional process-level helper is active, SDKs without a provider hook are redirected
   through the same proxy rather than being rejected solely for ignoring `HTTPS_PROXY`.
8. The helper never removes its redirect automatically after a proxy outage.

Until every fallback provider has a verified proxy-aware transport, a configured
`fallback_providers` or `fallback_model` chain is an invalid proxy-only configuration. The plugin
must reject it rather than allow a failed primary request to escape through an unverified route.

The status indicator is diagnostic. `unreachable` means that model operations should fail closed;
it does not mean that the plugin has been automatically disabled.

## Status contract

The Desktop indicator reads a plugin-scoped status endpoint. The endpoint returns only a safe
diagnostic projection:

```json
{
  "status": "reachable",
  "country_code": "US",
  "latency_ms": 3242
}
```

Possible states are `disabled`, `invalid`, `unreachable`, and `reachable`. Exit IP may be retained
for a diagnostic tooltip only if the SDK and logging path guarantee that it is not written to
logs; credentials and proxy URLs containing userinfo are never returned.

The probe is an observation of the configured proxy route. It is not proof that every provider,
OAuth flow, external CLI, or SDK uses that route unless the optional process-level helper reports
`active` and its real-path verification has passed.

## Security boundaries

- Store the credential-free proxy address in profile configuration.
- Store username/password in Hermes secret storage, bound to the exact address and profile.
- Reject embedded URL credentials rather than normalizing or echoing them.
- Use `trust_env=False` so ambient system proxy variables cannot silently change routing.
- Do not silently fall back to a direct model request when proxy-only routing is configured.
- Do not print credentials, credential-bearing URLs, or raw secret environment values.
- Use only documented provider hooks, plugin APIs, and `@hermes/plugin-sdk` imports.
- Keep the optional helper per-process; never install system-wide redirect rules.

## Scope of claims

Hook-covered provider scope targets registered Hermes `chat_completions` and `codex_responses`
providers (bypassing local loopback endpoints such as `lmstudio`, `localhost`, and `127.0.0.1`)
while preserving Hermes OAuth, headers, Responses API handling, and event processing. Native
`anthropic_messages` (`anthropic`, `minimax`, `commandcode-anthropic`), AWS `bedrock`, external
command-line clients, OAuth login/refresh traffic, and SDKs with independent transports remain
`unsupported/unverified` by the provider hook alone until explicitly tested or supported by
upstream core seams (`NousResearch/hermes-agent#168736`).

## Verification gates

Before publication, verify through real plugin discovery and a temporary Hermes home:

1. install and validate the single package;
2. confirm both halves appear in plugin capabilities and default to off;
3. enable only the provider half and verify Codex routing;
4. enable the Desktop half and verify the status bar in the official Desktop app;
5. verify reachable, invalid, unreachable, and disabled states;
6. verify that enabling the provider activates it together with Hermes startup;
7. stop the proxy and confirm model requests fail without direct fallback;
8. restore the proxy and confirm recovery uses the proxy without changing enablement;
9. confirm credentials are absent from config, status responses, and logs;
10. verify re-scan/update and removal without changing the Hermes executable.
11. with the optional helper enabled, run an unmodified SDK/library request that ignores
    `HTTPS_PROXY` and verify the proxy sees it through transparent redirection;
12. stop the proxy and verify the redirect remains installed, the connection fails/retries through
    the same proxy, and the helper does not silently allow direct traffic;
13. verify non-Hermes applications are unaffected.
