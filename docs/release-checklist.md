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
- [ ] Configure the real repository owner and release URL.
- [ ] Build `hermes-redirect.exe` from source.
- [ ] Download the pinned WinDivert runtime and verify archive, DLL, SYS hashes, and driver signature.
- [ ] Sign the helper executable, or deliberately omit `signer_subject` and document that decision.
- [ ] Push a `v*` tag and confirm the workflow publishes the ZIP, checksum, and `release-manifest.json`.
- [ ] Run `scripts/sync_release_manifest.py` with the generated manifest.
- [ ] Re-run validation and the isolated `Download → Verify → Install → Enable` E2E.

## Catalog and Desktop

- [ ] Submit the repository at a pinned commit for Hermes catalog admission.
- [ ] Install through `hermes plugins install hermes-egress-proxy` in a clean Hermes profile.
- [ ] Verify Settings exposes profiles and the protected credentials field.
- [ ] Verify the status popover shows provider and helper states independently.
- [ ] Verify UAC occurs only after artifact verification and explicit Enable.
- [ ] Verify the UI states the actual boundary: Hermes process tree, IPv4/TCP.

## Evidence boundary

Do not describe the plugin as universal traffic protection. Before expanding the support claim,
run separate end-to-end tests for IPv6, UDP/QUIC, WebSocket, OAuth refresh, external CLI processes,
independent SDK transports, and non-Hermes applications.
