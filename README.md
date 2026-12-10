# Hermes Egress Proxy

An optional Hermes plugin that routes supported model traffic through a profile-scoped HTTP or SOCKS5 proxy and adds a Desktop status indicator.

The package does not replace `Hermes.exe`, patch Hermes core, or change the Windows system proxy.

## What is included

- **Provider transport** — a proxy-bound HTTP client for the supported Hermes provider paths.
- **Desktop status** — proxy reachability, exit country, HTTPS latency, and helper state.
- **Optional Windows helper** — a separately enabled, administrator-approved redirect helper for Hermes, Desktop, the gateway, and approved descendants.

The helper currently covers **IPv4/TCP**. It is not a VPN and does not claim universal network coverage.

## Installation

After catalog admission:

```bash
hermes plugins install hermes-egress-proxy
```

Until then, install from a pinned repository commit as a custom plugin source.

Installation is inert by default. Enable the provider transport and Desktop half explicitly in Hermes plugin capabilities. The Windows helper is an additional explicit action and requires Administrator/UAC approval.

## Configuration

Open **Settings → Plugins → Hermes Egress Proxy → Agent settings** to manage named proxy profiles.
The Desktop status popover links directly to this page. Profile changes are written by Hermes' official
plugin settings surface and take effect on the next controlled transport/gateway activation.

Store only the credential-free proxy address in the active profile configuration:

```yaml
model_proxy:
  url: socks5://proxy-host:11743
```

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
downloads an unknown binary.

The helper does not start from a read-only status request. If the proxy disappears, the helper remains enabled; model operations fail closed and the status becomes `degraded` or `error` until the user explicitly restarts or disables it.

## Routing and support boundary

The provider half is fail-closed:

- no direct fallback is allowed while proxy-only mode is enabled;
- proxy failures do not disable the plugin or clear its configuration;
- retries use only the configured proxy;
- unverified fallback providers are rejected in proxy-only mode.

Verified provider scope currently covers the native Codex and Gemini paths exercised by the test suite. The following require separate end-to-end verification and are not claimed as supported by the status probe alone:

- IPv6;
- UDP/QUIC;
- WebSocket;
- OAuth refresh and device-login traffic;
- external CLI processes;
- Claude, Antigravity, Bedrock, and SDKs with independent transports;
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
