from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

from dashboard.helper_release import (
    HelperArtifact,
    download_artifact,
    extract_helper_archive,
    install_helper_archive,
    verify_artifact,
    verify_authenticode,
)


class HelperReleaseTests(unittest.TestCase):
    def test_parses_pinned_release_manifest(self) -> None:
        artifact = HelperArtifact.from_manifest({
            "version": "0.1.0",
            "filename": "helper.exe",
            "sha256": "a" * 64,
            "download_url": "https://releases.example.invalid/helper.exe",
            "signer_subject": "CN=Hermes",
        })
        self.assertEqual(artifact.signer_subject, "CN=Hermes")

    def test_rejects_incomplete_or_unsafe_release_manifest(self) -> None:
        with self.assertRaisesRegex(ValueError, "incomplete"):
            HelperArtifact.from_manifest({})
        with self.assertRaisesRegex(ValueError, "unsafe"):
            HelperArtifact.from_manifest({
                "version": "0.1.0",
                "filename": "../helper.exe",
                "sha256": "a" * 64,
                "download_url": "https://example.invalid/helper.exe",
            })

    def test_verifies_matching_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "helper.zip"
            path.write_bytes(b"release-bytes")
            artifact = HelperArtifact(
                version="0.1.0",
                filename="helper.zip",
                sha256="a7240e889d036c5a4a5538438f3863fc18085e08ff537f7b89b2295937457d8a",
                download_url="https://example.invalid/release.zip",
            )
            verify_artifact(path, artifact)

    def test_rejects_wrong_filename_and_checksum(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "other.zip"
            path.write_bytes(b"release-bytes")
            artifact = HelperArtifact("0.1.0", "helper.zip", "0" * 64, "https://example.invalid/release.zip")
            with self.assertRaisesRegex(ValueError, "filename"):
                verify_artifact(path, artifact)

            path.rename(Path(directory) / "helper.zip")
            with self.assertRaisesRegex(ValueError, "checksum"):
                verify_artifact(Path(directory) / "helper.zip", artifact)

    @patch("dashboard.helper_release.subprocess.run")
    def test_requires_valid_authenticode_signature(self, run) -> None:
        run.return_value.stdout = '{"Status":"Valid","SignerCertificate":{"Subject":"CN=Hermes"}}'
        verify_authenticode(Path("helper.exe"), expected_subject="CN=Hermes")
        run.assert_called_once()

    @patch("dashboard.helper_release.subprocess.run")
    def test_rejects_invalid_authenticode_signature(self, run) -> None:
        run.return_value.stdout = '{"Status":"NotSigned"}'
        with self.assertRaisesRegex(ValueError, "Authenticode"):
            verify_authenticode(Path("helper.exe"))

    @patch("dashboard.helper_release.subprocess.run")
    def test_rejects_missing_authenticode_output_without_leaking_details(self, run) -> None:
        run.return_value.stdout = None
        with self.assertRaisesRegex(ValueError, "Authenticode"):
            verify_authenticode(Path("helper.exe"))

    @patch("dashboard.helper_release.urlopen")
    def test_downloads_and_verifies_before_publishing(self, open_url) -> None:
        response = MagicMock()
        response.read.side_effect = [b"release-bytes", b""]
        open_url.return_value.__enter__.return_value = response
        artifact = HelperArtifact(
            "0.1.0",
            "helper.zip",
            "a7240e889d036c5a4a5538438f3863fc18085e08ff537f7b89b2295937457d8a",
            "https://releases.example.invalid/helper.zip",
        )
        with tempfile.TemporaryDirectory() as directory:
            result = download_artifact(artifact, Path(directory))
            self.assertEqual(result.read_bytes(), b"release-bytes")
            self.assertEqual(list(Path(directory).glob("*.download")), [])

    def test_rejects_insecure_or_embedded_credential_url(self) -> None:
        artifact = HelperArtifact("0.1.0", "helper.zip", "0" * 64, "http://example.invalid/helper.zip")
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            download_artifact(artifact, Path(tempfile.mkdtemp()))

    def test_extracts_archive_and_rejects_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "helper.zip"
            with ZipFile(archive, "w") as output:
                output.writestr("bin/hermes-redirect.exe", b"binary")
            extracted = extract_helper_archive(archive, root / "install")
            self.assertEqual(extracted[0].read_bytes(), b"binary")

            unsafe = root / "unsafe.zip"
            with ZipFile(unsafe, "w") as output:
                output.writestr("../outside.exe", b"bad")
            with self.assertRaisesRegex(ValueError, "unsafe path"):
                extract_helper_archive(unsafe, root / "unsafe-install")

    def test_installs_only_complete_helper_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "helper.zip"
            with ZipFile(archive, "w") as output:
                for name in ("hermes-redirect.exe", "WinDivert.dll", "WinDivert64.sys"):
                    output.writestr(name, name.encode())
            published = install_helper_archive(archive, root / "dist")
            self.assertEqual(len(published), 3)
            self.assertEqual((root / "dist" / "hermes-redirect.exe").read_bytes(), b"hermes-redirect.exe")

            incomplete = root / "incomplete.zip"
            with ZipFile(incomplete, "w") as output:
                output.writestr("hermes-redirect.exe", b"binary")
            with self.assertRaisesRegex(ValueError, "missing"):
                install_helper_archive(incomplete, root / "incomplete-dist")

    def test_skips_overwriting_identical_existing_runtime_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dist = root / "dist"
            dist.mkdir()
            (dist / "WinDivert64.sys").write_bytes(b"WinDivert64.sys")
            archive = root / "helper.zip"
            with ZipFile(archive, "w") as output:
                for name in ("hermes-redirect.exe", "WinDivert.dll", "WinDivert64.sys"):
                    output.writestr(name, name.encode())
            real_copyfile = shutil.copyfile

            def guarded_copy(src: Path, dst: Path):
                if Path(dst).name == "WinDivert64.sys":
                    raise PermissionError("locked driver")
                return real_copyfile(src, dst)

            with patch("dashboard.helper_release.shutil.copyfile", side_effect=guarded_copy):
                published = install_helper_archive(archive, dist)
            self.assertEqual([path.name for path in published], ["hermes-redirect.exe", "WinDivert.dll", "WinDivert64.sys"])
