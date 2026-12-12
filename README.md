# Hermes Egress Proxy

![Hermes Egress Proxy](docs/banner.png)

**English** | [Русский](README.ru.md)

An optional Hermes plugin that routes supported model traffic through a profile-scoped HTTP or SOCKS5 proxy and adds a Desktop status indicator (with English and Russian UI).

The package does not replace `Hermes.exe`, patch Hermes core, or change the Windows system proxy.

## What is included

- **Provider transport** — a proxy-bound HTTP client for the supported Hermes provider paths.
- **Desktop status** — proxy reachability, exit country, HTTPS latency, and helper state.
- **Optional Windows helper** — a separately enabled, administrator-approved redirect helper for Hermes, Desktop, the gateway, and approved descendants.

The helper currently covers **IPv4/TCP**. It is not a VPN and does not claim universal network coverage.

## Installation

Install directly from GitHub:

```bash
hermes plugins install Kernien/hermes-egress-proxy --enable
```

After catalog admission:

```bash
hermes plugins install hermes-egress-proxy
```

Installation is inert by default unless `--enable` is passed. The Windows helper is an additional explicit action and requires Administrator/UAC approval.

## Configuration

Open **Manage proxies** from the Desktop status popover (`/hermes-egress-proxy-settings`) or **Settings → Plugins → Hermes Egress Proxy → Agent settings** to manage named proxy profiles.
Profile changes (add, select, disable, delete) are persisted to `config.yaml` without touching protected credentials and require a controlled Gateway restart to take effect.

Store only credential-free proxy addresses in `config.yaml`:

```yaml
plugins:
  entries:
    hermes-egress-proxy:
      settings:
        enabled: true
        active_profile: default
        profiles:
          - id: default
            name: Default
            url: socks5://proxy-host:11743
```

Legacy single-proxy configuration (`model_proxy.url`) is also supported when no plugin profiles are configured.

The settings page provides a masked `credentials` field backed by the protected
`MODEL_PROXY_CREDENTIALS` secret. For one proxy it accepts:

```json
{"url":"socks5://proxy-host:11743","username":"...","password":"..."}
```

For named profiles it accepts one protected mapping:

```json
{"profiles":{"home":{"url":"socks5://home.example:1080","username":"...","password":"..."}}}
```

Never put credentials in `config.yaml`, a proxy URL, command-line arguments, status responses, logs, or error messages.

## Helper workflow

1. Install the plugin.
2. Configure and test the provider proxy.
3. Open the optional Windows helper card in the plugin UI.
4. Download and verify the pinned helper release.
5. Select **Enable helper** and approve UAC.
6. Confirm the status shows `active` and `IPv4/TCP` coverage.

The **Download helper** action is enabled only when the plugin contains a pinned release manifest.
The manifest binds the archive URL, archive SHA-256, helper executable SHA-256, and optional
Authenticode signer. Without that manifest the helper card remains unavailable; the plugin never
downloads an unknown binary. Current releases intentionally omit `signer_subject` and rely on
pinned archive and executable SHA-256 verification until an Authenticode code-signing certificate is configured.

The helper does not start from a read-only status request. If the proxy disappears, the helper remains enabled; model operations fail closed and the status becomes `degraded` or `error` until the user explicitly restarts or disables it.

## Routing and support boundary

At the **plugin hook level**, the provider half enforces a fail-closed policy:

- the plugin rejects unverified, closed, or stale `http_client` objects and unverified `fallback_providers` / `fallback_model` inside `build_client_kwargs_extras()`;
- constructed `httpx` clients use `trust_env=False` and fail closed on proxy outage without direct fallback;
- proxy failures do not disable the plugin or clear its saved configuration.

> **Runtime enforcement note:** Strict runtime fail-closed enforcement also depends on Hermes core propagating exceptions from `build_client_kwargs_extras()` and honoring `http_client` precedence (`NousResearch/hermes-agent#168736`). Until that upstream seam is updated, plugin-level rejection is documented separately from guaranteed runtime enforcement; see [`docs/verification.md`](docs/verification.md).

Hook-covered provider scope includes registered Hermes `chat_completions` and `codex_responses` providers (dynamically wrapped via `providers.list_providers()` / `providers.register_provider()`, with local loopback endpoints such as `lmstudio`, `localhost`, and `127.0.0.1` intentionally bypassed). Shared `api_mode` wrapping is classified as `hook-covered`, not `live-request-verified` against every external API. The following use separate transports outside `ProviderProfile.build_client_kwargs_extras()` or require separate end-to-end verification and remain `unsupported/unverified` by the provider transport alone:

- `anthropic_messages` native SDK providers (`anthropic`, `minimax`, `commandcode-anthropic`) and AWS `bedrock` (`bedrock_converse`) — on Windows, the optional `hermes-redirect` helper covers their `IPv4/TCP` traffic;
- IPv6;
- UDP/QUIC;
- WebSocket;
- OAuth refresh and device-login traffic;
- external CLI processes;
- independent SDK transports;
- every possible Hermes child-process route.

A green probe proves that the configured proxy is reachable. It does not prove that every network operation uses it.

For the runtime model, verification boundary, and release checks, see [`docs/runtime-model.md`](docs/runtime-model.md) and [`docs/verification.md`](docs/verification.md).
For the publication sequence, see [`docs/release-checklist.md`](docs/release-checklist.md).

SOCKS5 username/password authentication is not encrypted by SOCKS5 itself. Use a trusted network path or an encrypted tunnel to the proxy.

## Building the helper

The helper source is in `redirect-helper/`. The release process builds the Windows executable and downloads the pinned WinDivert runtime separately. Vendor binaries are not committed to the repository.

Local verification on Windows:

```powershell
cd redirect-helper
& 'C:\Program Files\Go\bin\go.exe' test ./...
& 'C:\Program Files\Go\bin\go.exe' vet ./...
& 'C:\Program Files\Go\bin\go.exe' build ./cmd/hermes-redirect
```

The helper requires Administrator privileges because it uses a per-process WinDivert redirect. It must not be used as a system-wide traffic redirect.

After publishing a helper GitHub Release, install its generated manifest into the plugin package:

```bash
python scripts/sync_release_manifest.py path/to/release-manifest.json
```

The command validates the HTTPS URL, archive filename, archive SHA-256, and executable SHA-256
before writing `redirect-helper/release-manifest.json`. Do not hand-edit this file or replace it with
an unverified URL.

## Development checks

```bash
PYTHONPATH=. python -W error::ResourceWarning -m unittest discover -s tests -v
node --check desktop/plugin.js
hermes plugins validate .
```

## License

The plugin and helper source are released under the [MIT License](LICENSE). WinDivert is a separately
licensed dependency and is downloaded and verified during the release build; its license applies to
the bundled runtime.
