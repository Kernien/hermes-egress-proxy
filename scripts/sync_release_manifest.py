#!/usr/bin/env python3
"""Install a verified GitHub Release manifest into the plugin package."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import tempfile
from urllib.parse import urlsplit


_HEX = frozenset("0123456789abcdefABCDEF")


def validate_manifest(data: object) -> dict[str, object]:
    if not isinstance(data, dict):
        raise ValueError("release manifest must be an object")
    required = ("version", "filename", "sha256", "executable_sha256", "download_url")
    if any(not isinstance(data.get(key), str) or not data[key].strip() for key in required):
        raise ValueError("release manifest is incomplete")
    if not data["filename"].endswith(".zip") or Path(data["filename"]).name != data["filename"]:
        raise ValueError("release archive filename is unsafe")
    for key in ("sha256", "executable_sha256"):
        value = data[key]
        if len(value) != 64 or any(char not in _HEX for char in value):
            raise ValueError(f"{key} is invalid")
    parsed = urlsplit(data["download_url"])
    if parsed.scheme != "https" or parsed.username or parsed.password:
        raise ValueError("release URL must be HTTPS without embedded credentials")
    return data


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    data = validate_manifest(json.loads(args.manifest.read_text(encoding="utf-8")))
    destination = args.root / "redirect-helper" / "release-manifest.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=destination.parent, delete=False) as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")
        temporary = Path(stream.name)
    temporary.replace(destination)
    print(f"Installed release manifest for {data['version']} at {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
