import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from click.testing import CliRunner
from googleapiclient.errors import HttpError
from httplib2 import Response

from google_cli.cli import cli


class FakeMediaDownload:
    def __init__(self, fh, request):
        self.fh = fh
        self.chunks = iter((b"first ", b"second"))

    def next_chunk(self):
        chunk = next(self.chunks)
        self.fh.write(chunk)
        return None, chunk == b"second"


class DriveDownloadTests(unittest.TestCase):
    def setUp(self):
        self.runner = CliRunner()
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.cwd = self.base / "workdir"
        self.cwd.mkdir()
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.cwd)
        self.files = Mock()
        service = Mock()
        service.files.return_value = self.files
        self.enterContext(patch("google_cli.drive.build_service", return_value=service))
        self.media = self.enterContext(patch(
            "google_cli.drive.MediaIoBaseDownload", side_effect=FakeMediaDownload))

    def download(self, name, *args, file_id="FILEID"):
        self.files.get.return_value.execute.return_value = {"name": name}
        return self.runner.invoke(cli, ["drive", "download", file_id, *args])

    def assert_rejected(self, result):
        self.assertEqual(result.exit_code, 1, result.output)
        self.assertIn("error:", result.stderr)

    def test_remote_filename_cannot_escape(self):
        outside = self.base / "pwned.txt"
        for name in ("../pwned.txt", str(outside), "subdir/pwned.txt",
                     "..\\pwned.txt", ".", "..", "bad\x00name"):
            with self.subTest(name=name):
                self.assert_rejected(self.download(name))
                self.assertFalse(outside.exists())
                self.assertEqual(list(self.cwd.iterdir()), [])
        self.media.assert_not_called()

    def test_explicit_output_cannot_escape(self):
        outside = self.base / "pwned.txt"
        sibling = self.cwd.with_name(self.cwd.name + "-sibling")
        sibling.mkdir()
        for out in (str(outside), "../pwned.txt", str(sibling / "pwned.txt"),
                    "subdir/../../pwned.txt", "", ".", str(self.cwd)):
            with self.subTest(out=out):
                self.assert_rejected(self.download("report.txt", "--out", out))
        self.assertFalse(outside.exists())
        self.assertEqual(list(sibling.iterdir()), [])
        self.assertEqual(list(self.cwd.iterdir()), [])
        self.media.assert_not_called()

    def test_default_destination_and_file_id_fallback(self):
        for name, expected in (("Quarterly report.txt", "Quarterly report.txt"),
                               (None, "FILEID")):
            with self.subTest(name=name):
                result = self.download(name)
                self.assertEqual(result.exit_code, 0, result.output)
                self.assertEqual(json.loads(result.stdout)["savedTo"], expected)
                self.assertEqual(Path(expected).read_bytes(), b"first second")
        self.assert_rejected(self.download(None, file_id="../pwned.txt"))
        self.assertFalse((self.base / "pwned.txt").exists())

    def test_safe_explicit_output_overrides_remote_name(self):
        Path("reports").mkdir()
        for out in ("./reports/local.txt", str(self.cwd / "reports" / "absolute.txt")):
            with self.subTest(out=out):
                result = self.download("../pwned.txt", "--out", out)
                self.assertEqual(result.exit_code, 0, result.output)
                self.assertEqual(json.loads(result.stdout)["savedTo"], out)
                self.assertEqual(Path(out).read_bytes(), b"first second")

    def test_symlink_destinations_are_rejected(self):
        outside = self.base / "outside.txt"
        outside.write_bytes(b"original")
        Path("linked.txt").symlink_to(outside)
        Path("dangling.txt").symlink_to(self.base / "missing.txt")
        for name in ("linked.txt", "dangling.txt"):
            with self.subTest(name=name):
                self.assert_rejected(self.download(name))
                self.assert_rejected(self.download("safe.txt", "--out", name))
        self.assertEqual(outside.read_bytes(), b"original")
        self.assertFalse((self.base / "missing.txt").exists())
        self.media.assert_not_called()

    def test_symlink_parents_are_rejected(self):
        Path("linked-dir").symlink_to(self.base, target_is_directory=True)
        Path("real-dir").mkdir()
        Path("internal-link").symlink_to("real-dir", target_is_directory=True)
        for out in ("linked-dir/pwned.txt", "internal-link/pwned.txt"):
            with self.subTest(out=out):
                self.assert_rejected(self.download("report.txt", "--out", out))
        self.assertFalse((self.base / "pwned.txt").exists())
        self.assertEqual(list(Path("real-dir").iterdir()), [])
        self.media.assert_not_called()

    def test_no_overwrite_of_files_or_hard_links(self):
        existing = Path("existing.txt")
        existing.write_bytes(b"original")
        outside = self.base / "outside.txt"
        outside.write_bytes(b"outside original")
        os.link(outside, "hardlink.txt")
        for name in ("existing.txt", "hardlink.txt"):
            with self.subTest(name=name):
                self.assert_rejected(self.download(name))
                self.assert_rejected(self.download("safe.txt", "--out", name))
        self.assertEqual(existing.read_bytes(), b"original")
        self.assertEqual(outside.read_bytes(), b"outside original")
        self.media.assert_not_called()

    def test_failed_download_can_be_retried(self):
        def failing_download(fh, request):
            fh.write(b"partial content")
            return Mock(next_chunk=Mock(side_effect=HttpError(
                Response({"status": "500"}), b"failed")))

        self.media.side_effect = failing_download
        self.assert_rejected(self.download("report.txt"))
        self.assertFalse(Path("report.txt").exists())

        self.media.side_effect = FakeMediaDownload
        result = self.download("report.txt")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(Path("report.txt").read_bytes(), b"first second")


if __name__ == "__main__":
    unittest.main()
