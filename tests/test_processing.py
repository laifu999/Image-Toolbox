import os
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageCms

from app.core.compression import CompressionSpec
from app.core.conversion import ConversionOptions, convert_image
from app.core.geometry import RESAMPLING, ResizeSpec
from app.core.images import open_image
from app.core.metadata import MetadataOptions, clean_metadata
from app.core.rename import RenameItem, run_rename


class ProcessingTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.output = self.folder / "結果"
        self.output.mkdir()
        self.path = self.folder / "雜訊 原圖.png"
        with Image.frombytes("RGB", (420, 280), random.Random(42).randbytes(420 * 280 * 3)) as image:
            image.save(self.path)

    def compress(self, name, spec, quality=90, path=None):
        return convert_image(path or self.path, ConversionOptions(name, self.output, quality, compression=spec))

    def resize(self, spec, path=None, keep_exif=True):
        return convert_image(path or self.path, ConversionOptions("PNG", self.output,
                                                                  keep_exif=keep_exif, resize=spec))

    def test_jpg_and_webp_explicit_quality(self):
        for codec in ("JPG", "WebP"):
            with self.subTest(codec=codec):
                low = self.compress(codec, CompressionSpec(), 28)
                high = self.compress(codec, CompressionSpec(), 91)
                self.assertEqual((low.status, high.status), ("success", "success"))
                self.assertLess(low.output_bytes, high.output_bytes)
                self.assertEqual(low.output_size, (420, 280))
                self.assertNotEqual(low.output, high.output)
                self.assertTrue(self.path.exists())

    def test_same_folder_outputs_protect_original_and_existing_files(self):
        source = self.folder / "來源.png"
        exif = Image.Exif()
        exif[271] = "Test camera"
        with Image.new("RGB", (80, 48), "#273546") as image:
            image.save(source, exif=exif)
        original = source.read_bytes()
        occupied = self.folder / "來源_1.png"
        occupied.write_bytes(self.path.read_bytes())
        occupied_content = occupied.read_bytes()

        outputs = (
            convert_image(source, ConversionOptions("PNG")),
            convert_image(source, ConversionOptions("PNG", compression=CompressionSpec())),
            convert_image(source, ConversionOptions("PNG", resize=ResizeSpec("percent", amount=50))),
            clean_metadata(source, MetadataOptions(scope="all")),
        )
        for index, result in enumerate(outputs, 2):
            with self.subTest(index=index):
                self.assertEqual(result.status, "success", result)
                self.assertEqual(result.output, self.folder / f"來源_{index}.png")

        for copy in (True, False):
            conflict = run_rename((RenameItem(source, occupied),), copy)
            self.assertEqual(conflict.status, "failed", conflict)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(occupied.read_bytes(), occupied_content)

    def test_png_and_preserving_webp_decode_to_exact_pixels(self):
        path = self.folder / "透明 原始.png"
        with Image.new("RGBA", (320, 180), (20, 100, 200, 110)) as source:
            source.putpixel((0, 0), (3, 22, 141, 0))
            source.save(path, compress_level=0)
            original = source.tobytes()
        for codec in ("PNG", "WebP"):
            result = self.compress(codec, CompressionSpec("preserve"), path=path)
            self.assertEqual(result.status, "success", result)
            self.assertLess(result.output_bytes, path.stat().st_size)
            with Image.open(result.output) as image:
                self.assertEqual(image.convert("RGBA").tobytes(), original)

    def test_targets_and_png_shrink_permission(self):
        for codec in ("JPG", "WebP"):
            with self.subTest(codec=codec):
                result = self.compress(codec, CompressionSpec("target", 25000))
                self.assertEqual(result.status, "success", result)
                self.assertLessEqual(result.output_bytes, 25000)
                self.assertEqual(result.output_size, (420, 280))
        blocked = self.compress("PNG", CompressionSpec("target", 12000))
        self.assertEqual(blocked.status, "failed")
        self.assertIn("禁止降低解析度", blocked.message)
        self.assertFalse(list(self.output.glob("*.partial")))
        shrunk = self.compress("PNG", CompressionSpec("target", 12000, True))
        self.assertEqual(shrunk.status, "success", shrunk)
        self.assertLessEqual(shrunk.output_bytes, 12000)
        self.assertLess(shrunk.output_size[0], 420)
        impossible = self.compress("JPG", CompressionSpec("target", 1, True))
        self.assertEqual(impossible.status, "failed")
        self.assertIsNone(impossible.output)
        self.assertFalse(list(self.output.glob("*.partial")))

    def test_resize_modes_aspect_and_resampling(self):
        geometry = (
            (ResizeSpec("dimensions", 150, 120, lock_ratio=False), (150, 120)),
            (ResizeSpec("dimensions", 150, 120), (150, 100)),
            (ResizeSpec("percent", amount=50), (210, 140)),
            (ResizeSpec("longest", amount=120), (120, 80)),
            (ResizeSpec("shortest", amount=120), (180, 120)),
            (ResizeSpec("percent", amount=200), (420, 280)),
            (ResizeSpec("percent", amount=200, only_shrink=False), (840, 560)),
            (ResizeSpec("print", 50, 25, lock_ratio=False, only_shrink=False, dpi=254), (500, 250)),
        )
        for spec, size in geometry:
            with self.subTest(spec=spec):
                result = self.resize(spec)
                self.assertEqual((result.status, result.output_size), ("success", size), result)
                with Image.open(result.output) as image:
                    self.assertEqual(image.size, size)
                    if spec.dpi:
                        self.assertAlmostEqual(image.info["dpi"][0], spec.dpi, delta=0.05)
        for method in RESAMPLING:
            result = self.resize(ResizeSpec("percent", amount=50, method=method))
            self.assertEqual(result.status, "success")

    def test_dpi_metadata_only_alpha_icc_and_exif(self):
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        exif = Image.Exif()
        exif[271] = "test camera"
        path = self.folder / "透明 ICC.png"
        with Image.new("RGBA", (110, 70), (8, 94, 156, 140)) as source:
            source.save(path, dpi=(72, 72), exif=exif, icc_profile=profile)
            original_pixels = source.tobytes()
        dpi = self.resize(ResizeSpec("dpi", dpi=300), path)
        with Image.open(dpi.output) as image:
            self.assertEqual(image.size, (110, 70))
            self.assertEqual(image.tobytes(), original_pixels)
            self.assertEqual(image.info["icc_profile"], profile)
            self.assertAlmostEqual(image.info["dpi"][0], 300, delta=0.05)
            self.assertEqual(image.getexif()[271], "test camera")
            self.assertEqual(image.getexif()[282], 300)
        smaller = self.resize(ResizeSpec("percent", amount=50), path, keep_exif=False)
        with Image.open(smaller.output) as image:
            self.assertEqual(image.size, (55, 35))
            self.assertEqual(image.getpixel((4, 4))[3], 140)
            self.assertEqual(image.info["icc_profile"], profile)
            self.assertNotIn(271, image.getexif())
        incompatible = convert_image(path, ConversionOptions("JPG", self.output, resize=ResizeSpec("dpi", dpi=300)))
        self.assertEqual(incompatible.status, "failed")

    @unittest.skipUnless(os.environ.get("IMAGE_TOOLBOX_IPHONE_X") and os.environ.get("IMAGE_TOOLBOX_IPHONE_15_PRO"),
                         "provide local PhotoPrism iPhone fixtures for the camera regression")
    def test_public_iphone_main_images_and_gain_map(self):
        for env, expected in (("IMAGE_TOOLBOX_IPHONE_X", (4032, 3024)),
                              ("IMAGE_TOOLBOX_IPHONE_15_PRO", (3024, 4032))):
            source = Path(os.environ[env])
            with open_image(source) as photo:
                self.assertEqual(photo.size, expected)
                self.assertTrue(photo.info["primary"])
                icc = photo.info["icc_profile"]
                reference = photo.getpixel((75, 110))
                if env.endswith("15_PRO"):
                    self.assertIn("urn:com:apple:photo:2020:aux:hdrgainmap", photo.info["aux"])
            for codec in ("PNG", "JPG"):
                result = convert_image(source, ConversionOptions(codec, self.output))
                self.assertEqual((result.status, result.output_size, result.output_count),
                                 ("success", expected, 1), result)
                with Image.open(result.output) as image:
                    self.assertEqual(image.info["icc_profile"], icc)
                    self.assertIn(image.getexif().get(274), (1, None))
                    if codec == "PNG":
                        self.assertEqual(image.getpixel((75, 110)), reference)
                if env.endswith("15_PRO"):
                    self.assertIn("輔助影像", result.message)
            if env.endswith("15_PRO"):
                blocked = convert_image(source, ConversionOptions("PNG", self.output, heif_primary=False))
                self.assertEqual(blocked.status, "skipped")
