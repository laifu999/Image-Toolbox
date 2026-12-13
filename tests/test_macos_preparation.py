"""Host-side checks for the platform boundaries and portable build assets."""

import os
from pathlib import Path
import tempfile
import unittest
from unicodedata import normalize
from unittest.mock import patch

from PIL import Image

from app.core.rename import RenameItem, run_rename
from app.integration.instance import private_socket_directory
from app.utils.paths import ASSETS


class MacOSPreparationTests(unittest.TestCase):
    def test_macos_rename_handles_case_and_unicode_without_overwriting(self):
        with tempfile.TemporaryDirectory() as folder, patch("sys.platform", "darwin"):
            root = Path(folder)
            source = root / "相片 café.png"
            source.write_bytes(b"source")
            target = root / "相片 café.PNG"
            occupied = root / "已存在.png"
            occupied.write_bytes(b"occupied")
            self.assertEqual(run_rename((RenameItem(source, occupied),), False).status, "failed")
            self.assertEqual(occupied.read_bytes(), b"occupied")
            result = run_rename((RenameItem(source, target),), False)
            self.assertEqual(result.status, "success", result.message)
            self.assertEqual(target.read_bytes(), b"source")
            self.assertIn(target.name, {normalize("NFC", item.name) for item in root.iterdir()})

    @unittest.skipUnless(hasattr(os, "getuid"), "POSIX directory permissions")
    def test_socket_directory_rejects_public_access(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = private_socket_directory(Path(folder), os.getuid())
            directory.chmod(0o755)
            with self.assertRaises(OSError):
                private_socket_directory(Path(folder), os.getuid())

    def test_icns_contains_retina_representations(self):
        with Image.open(ASSETS / "icons" / "icon.icns") as artwork:
            self.assertEqual(artwork.format, "ICNS")
            self.assertTrue({(16, 16, 2), (32, 32, 2), (128, 128, 2), (512, 512, 2)}
                            .issubset(artwork.info["sizes"]))
            artwork.load()
            self.assertEqual(artwork.size, (1024, 1024))
            self.assertEqual(artwork.mode, "RGBA")
