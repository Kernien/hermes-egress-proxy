"""Pinned helper artifact verification primitives."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import subprocess
import shutil
import tempfile
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from zipfile import ZipFile, BadZipFile


@dataclass(frozen=True, slots=True)
class HelperArtifact:
    version: str
    filename: str
    sha256: str
    download_url: str
    signer_subject: str | None = None
    executable_sha256: str | None = None

    @classmethod
    def from_manifest(cls, data: object) -> "HelperArtifact":
        if not isinstance(data, dict):
            raise ValueError("helper release manifest must be an object")
        required = ("version", "filename", "sha256", "download_url")
        if any(not isinstance(data.get(key), str) or not data[key].strip() for key in required):
            raise ValueError("helper release manifest is incomplete")
        artifact = cls(
            version=data["version"],
            filename=data["filename"],
            sha256=data["sha256"],
            download_url=data["download_url"],
            signer_subject=data.get("signer_subject"),
            executable_sha256=data.get("executable_sha256"),
        )
        if Path(artifact.filename).name != artifact.filename:
            raise ValueError("helper release filename is unsafe")
        if len(artifact.sha256) != 64 or any(char not in "0123456789abcdefABCDEF" for char in artifact.sha256):
            raise ValueError("helper release checksum is invalid")
        if artifact.signer_subject is not None and not isinstance(artifact.signer_subject, str):
            raise ValueError("helper release signer subject is invalid")
        if artifact.executable_sha256 is not None:
            if not isinstance(artifact.executable_sha256, str) or len(artifact.executable_sha256) != 64:
                raise ValueError("helper executable checksum is invalid")
            if any(char not in "0123456789abcdefABCDEF" for char in artifact.executable_sha256):
                raise ValueError("helper executable checksum is invalid")
        return artifact


def sha256_file(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_artifact(path: Path, artifact: HelperArtifact) -> None:
    expected = artifact.sha256.strip().lower()
    if len(expected) != 64 or any(char not in "0123456789abcdef" for char in expected):
        raise ValueError("helper release checksum is invalid")
    if path.name != artifact.filename:
        raise ValueError("helper artifact filename does not match the release manifest")
    if sha256_file(path) != expected:
        raise ValueError("helper artifact checksum does not match the release manifest")


def verify_authenticode(path: Path, *, expected_subject: str | None = None) -> None:
    """Require a valid Windows Authenticode signature for a helper executable."""
    command = (
        "$signature = Get-AuthenticodeSignature -LiteralPath "
        f"{json.dumps(str(path))}; $signature | ConvertTo-Json -Compress"
    )
    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        signature = json.loads(completed.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, TypeError) as exc:
        raise ValueError("helper Authenticode verification failed") from exc
    if signature.get("Status") != "Valid":
        raise ValueError("helper Authenticode signature is not valid")
    if expected_subject and signature.get("SignerCertificate", {}).get("Subject") != expected_subject:
        raise ValueError("helper Authenticode signer does not match the release manifest")


def download_artifact(
    artifact: HelperArtifact,
    destination: Path,
    *,
    max_bytes: int = 250 * 1024 * 1024,
) -> Path:
    """Download one pinned artifact to a temporary file, then atomically publish it."""
    parsed = urlparse(artifact.download_url)
    if parsed.scheme != "https" or parsed.username or parsed.password:
        raise ValueError("helper release URL must be HTTPS without embedded credentials")
    if Path(artifact.filename).name != artifact.filename:
        raise ValueError("helper release filename is unsafe")
    destination.mkdir(parents=True, exist_ok=True)
    final_path = destination / artifact.filename
    request = Request(artifact.download_url, headers={"User-Agent": "Hermes-Egress-Proxy"})
    with tempfile.TemporaryDirectory(dir=destination) as temporary_directory:
        temporary_path = Path(temporary_directory) / artifact.filename
        try:
            with urlopen(request, timeout=30) as response, temporary_path.open("wb") as stream:
                total = 0
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError("helper release is larger than the allowed limit")
                    stream.write(chunk)
            verify_artifact(temporary_path, artifact)
            temporary_path.replace(final_path)
            return final_path
        except Exception:
            raise


def extract_helper_archive(archive: Path, destination: Path, *, max_bytes: int = 500 * 1024 * 1024) -> tuple[Path, ...]:
    """Extract a verified ZIP into a staging directory without allowing traversal."""
    destination.mkdir(parents=True, exist_ok=True)
    extracted: list[Path] = []
    try:
        with ZipFile(archive) as source:
            total = 0
            for member in source.infolist():
                relative = Path(member.filename)
                if relative.is_absolute() or ".." in relative.parts:
                    raise ValueError("helper archive contains an unsafe path")
                if member.is_dir():
                    continue
                total += member.file_size
                if total > max_bytes:
                    raise ValueError("helper archive is larger than the allowed limit")
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                with source.open(member) as input_stream, target.open("wb") as output_stream:
                    output_stream.write(input_stream.read())
                extracted.append(target)
    except (OSError, BadZipFile) as exc:
        raise ValueError("helper archive could not be extracted") from exc
    return tuple(extracted)


def install_helper_archive(
    archive: Path,
    destination: Path,
    *,
    required_files: tuple[str, ...] = ("hermes-redirect.exe", "WinDivert.dll", "WinDivert64.sys"),
    signer_subject: str | None = None,
) -> tuple[Path, ...]:
    """Stage, validate, and publish the helper files without requiring UAC."""
    if any(Path(name).name != name for name in required_files):
        raise ValueError("required helper filename is unsafe")
    with tempfile.TemporaryDirectory() as staging:
        staged_root = Path(staging)
        extract_helper_archive(archive, staged_root)
        staged_files = tuple(staged_root / name for name in required_files)
        if any(not path.is_file() for path in staged_files):
            raise ValueError("helper archive is missing a required runtime file")
        if signer_subject:
            verify_authenticode(staged_root / required_files[0], expected_subject=signer_subject)
        destination.mkdir(parents=True, exist_ok=True)
        published: list[Path] = []
        for source in staged_files:
            target = destination / source.name
            if not (target.is_file() and sha256_file(target) == sha256_file(source)):
                shutil.copyfile(source, target)
            published.append(target)
        return tuple(published)
