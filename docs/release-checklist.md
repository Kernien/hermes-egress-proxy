# Release checklist

Use this checklist before publishing `Hermes Egress Proxy` or submitting it to the Hermes catalog.

## Source and packaging

- [x] One canonical plugin ID: `hermes-egress-proxy`.
- [x] Root MIT license is present.
- [x] No committed helper binaries, WinDivert files, runtime snapshots, credentials, or test homes.
- [x] Helper source is under `redirect-helper/`; the helper is not a second Hermes plugin.
- [x] `.gitignore` excludes local caches, secrets, build output, and vendor binaries.

## Automated checks

Run from the repository root:

```bash
PYTHONPATH=. python -W error::ResourceWarning -m unittest discover -s tests -v
node --check desktop/plugin.js
hermes plugins validate .
cd redirect-helper && go test ./... && go vet ./...
```

The release candidate must pass all four checks from a fresh copy of the source tree.

## Helper release

- [x] Create the public GitHub repository: https://github.com/Kernien/hermes-egress-proxy
- [x] Configure the real repository owner and release URL.
- [x] Build `hermes-redirect.exe` from source (in GitHub Actions release workflow).
- [x] Download the pinned WinDivert runtime and verify archive, DLL, and SYS hashes.
- [x] Deliberately omit `signer_subject` until an Authenticode certificate is configured and document that decision in `README.md` / `README.ru.md`.
- [x] Keep `version` in `plugin.yaml` aligned with the release tag.
- [x] Push a `v*` tag and confirm the workflow publishes the ZIP, checksum, and `release-manifest.json`.
- [x] Run `scripts/sync_release_manifest.py` with the generated manifest.
- [x] Re-run validation and the isolated `Download → Verify → Install` E2E.

## Catalog and Desktop

- [ ] Submit the repository at a pinned commit for Hermes catalog admission.
- [x] Install through `hermes plugins install Kernien/hermes-egress-proxy --enable` in a clean Hermes profile.
- [x] Verify Settings exposes profiles and the protected credentials field.
- [x] Verify the status popover shows provider and helper states independently.
- [x] Verify UAC occurs only after artifact verification and explicit Enable.
- [x] Verify the UI states the actual boundary: Hermes process tree, IPv4/TCP.

## Evidence boundary

Do not describe the plugin as universal traffic protection. Before expanding the support claim,
run separate end-to-end tests for IPv6, UDP/QUIC, WebSocket, OAuth refresh, external CLI processes,
independent SDK transports, and non-Hermes applications.
