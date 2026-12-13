import errno
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pillow_heif
from PIL import Image, ImageChops, ImageCms, PngImagePlugin

from gain_map_fixture import APPLE_GAIN_MAP_XMP, write_gain_map_jpeg

from app.core.codecs import output_formats, read_codecs
from app.core.conversion import ICO_SIZES, ConversionOptions, convert_image
from app.core.images import open_image
from app.core.paths import save_unique


class ConversionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "測試 資料夾（圖片 & 1）"
        self.root.mkdir()
        self.output = self.root / "轉換 結果"
        self.output.mkdir()
        read_codecs()

    def image(self, name, mode="RGB", size=(82, 46), color=None, **metadata):
        path = self.root / name
        with Image.new(mode, size, color) as image:
            image.save(path, **metadata)
        return path

    def convert(self, source, format, **options):
        result = convert_image(source, ConversionOptions(format, folder=self.output, **options))
        self.assertEqual(result.status, "success", result)
        self.assertEqual(result.output_bytes, result.output.stat().st_size)
        with Image.open(result.output) as image:
            self.assertEqual(image.size, result.output_size)
            image.load()
        return result.output

    def test_all_read_write_capabilities(self):
        self.assertEqual(output_formats(), ("PNG", "JPG", "WebP", "BMP", "TIFF", "ICO", "HEIC", "HEIF"))
        source = self.image("來源.png", size=(64, 64), color="#305aa1")
        for format in output_formats():
            with self.subTest(format=format):
                output = self.convert(source, format)
                self.convert(output, "PNG")

    def test_unavailable_paths_and_write_failure_preserve_original(self):
        source = self.image("原始.png")
        original = source.read_bytes()
        options = ConversionOptions("PNG", folder=self.output)
        missing = convert_image(self.root / "不存在.png", options)
        self.assertEqual((missing.status, missing.message), ("failed", "找不到來源檔案。"))
        invalid_folder = convert_image(source, ConversionOptions("PNG", folder=self.root / "不存在"))
        self.assertEqual((invalid_folder.status, invalid_folder.message), ("failed", "輸出資料夾不存在。"))
        with patch("app.core.paths.mkstemp", side_effect=PermissionError(errno.EACCES, "denied")):
            denied = convert_image(source, options)
        self.assertEqual((denied.status, denied.message), ("failed", "無法寫入輸出資料夾，請確認權限。"))

        def full_disk(_pixels, stream, **_options):
            stream.write(b"incomplete")
            raise OSError(errno.ENOSPC, "disk full")

        with patch.object(Image.Image, "save", full_disk):
            failed = convert_image(source, options)
        self.assertEqual((failed.status, failed.message), ("failed", "儲存空間不足，無法寫入完整的輸出檔案。"))
        self.assertEqual(list(self.output.iterdir()), [])
        self.assertEqual(source.read_bytes(), original)

    def test_real_heic_and_heif_conversion(self):
        # The native HEVC encoder writes a real ISO BMFF image with an HEIC brand.
        exif = Image.Exif()
        exif[274] = 6
        exif[271] = "HEIC fixture"
        source = self.image("編碼測試.heic", format="HEIF", color="#9a3200", exif=exif)
        self.assertEqual(pillow_heif.get_file_mimetype(source), "image/heic")
        self.assertIn(b"ftyp", source.read_bytes()[:16])
        for extension in ("PNG", "JPG"):
            with self.subTest(extension=extension):
                with Image.open(self.convert(source, extension)) as result:
                    self.assertEqual(result.size, (46, 82))
                    self.assertEqual(result.getexif()[271], "HEIC fixture")
                    self.assertIn(result.getexif().get(274), (None, 1))
        heif = self.convert(source, "HEIF")
        self.assertEqual(pillow_heif.get_file_mimetype(heif), "image/heic")
        baked = self.image("容器旋轉.heic", format="HEIF", color="#9a3200", exif=exif.tobytes())
        with Image.open(baked) as rotated:
            self.assertEqual(rotated.size, (46, 82))
        with Image.open(self.convert(baked, "PNG")) as result:
            self.assertEqual(result.size, (46, 82))

    def test_apple_gain_map_jpeg_outputs_only_the_oriented_sdr_base(self):
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        source = write_gain_map_jpeg(self.root / "匯出相片.JPG", icc_profile=profile)
        original = source.read_bytes()
        with open_image(source) as base:
            self.assertEqual((base.format, base.n_frames), ("MPO", 2))
            with base.transpose(Image.Transpose.ROTATE_270) as expected:
                for format, codec in (("PNG", "PNG"), ("JPG", "JPEG")):
                    result = convert_image(source, ConversionOptions(format, self.output))
                    self.assertEqual((result.status, result.output_count), ("success", 1), result)
                    self.assertIn("未保留 HDR 增益圖", result.message)
                    with Image.open(result.output) as output:
                        self.assertEqual((output.format, output.mode, output.size), (codec, "RGB", (48, 64)))
                        self.assertEqual(output.info["icc_profile"], profile)
                        self.assertEqual(output.getexif()[271], "Primary fixture")
                        self.assertNotIn(274, output.getexif())
                        if format == "PNG":
                            self.assertIsNone(ImageChops.difference(output, expected).getbbox())
        with Image.open(self.convert(source, "PNG", auto_orient=False)) as raw:
            self.assertEqual(raw.size, (64, 48))
            self.assertEqual(raw.getexif()[274], 6)
        self.assertEqual(source.read_bytes(), original)

    def test_mpo_without_identified_sdr_base_or_with_unwanted_loss_is_skipped(self):
        primary_hdr_xmp = b'<x xmlns:hdrgm="http://ns.adobe.com/hdr-gain-map/1.0/" hdrgm:BaseRenditionIsHDR="True"/>'
        cases = (
            ({"auxiliary_xmp": None}, {}, "無法確認 MPO"),
            ({"auxiliary_xmp": None, "base_xmp": APPLE_GAIN_MAP_XMP}, {}, "無法確認 MPO"),
            ({"auxiliary_xmp": APPLE_GAIN_MAP_XMP.replace(b"131072", b"196608")}, {}, "無法確認 MPO"),
            ({"base_xmp": primary_hdr_xmp}, {}, "HDR 色彩"),
            ({}, {"heif_primary": False}, "含 JPEG HDR 增益圖"),
            ({}, {"frames": "all"}, "請選擇第一張"),
            ({}, {"frames": "index", "frame_index": 2}, "請選擇第一張"),
        )
        for fixture, options, reason in cases:
            with self.subTest(fixture=fixture, options=options):
                path = write_gain_map_jpeg(self.root / "多圖片.jpg", **fixture)
                result = convert_image(path, ConversionOptions("PNG", self.output, **options))
                self.assertEqual(result.status, "skipped", result)
                self.assertIn(reason, result.message)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_heif_sequence_mime_keeps_the_conversion_guard(self):
        source = self.image("影像序列.heic", format="HEIF", size=(64, 48))
        data = source.read_bytes()
        self.assertEqual(data[4:12], b"ftypheic")
        # Construct a sequence-branded container with a decodable still image.
        source.write_bytes(data[:8] + b"hevc" + data[12:])
        with open_image(source) as image:
            self.assertEqual(image.custom_mimetype, "image/heic-sequence")
            image.load()
        result = convert_image(source, ConversionOptions("PNG", self.output))
        self.assertEqual(result.status, "skipped", result)
        self.assertIn("影像序列", result.message)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_png_jpg_webp_and_large_image(self):
        png = self.image("大尺寸.png", size=(5000, 3000), color=(84, 127, 154))
        jpg = self.convert(png, "JPG", quality=83)
        with Image.open(self.convert(jpg, "PNG")) as result:
            self.assertEqual(result.size, (5000, 3000))
        webp = self.image("灰階.webp", color=(200, 200, 200))
        self.convert(webp, "PNG")
        gray = self.image("灰階.png", mode="L", color=100)
        with Image.open(self.convert(gray, "JPG")) as result:
            self.assertEqual(result.mode, "L")
        cmyk = self.image("印刷.jpg", mode="CMYK", color=(0, 255, 255, 0))
        with Image.open(self.convert(cmyk, "PNG")) as result:
            self.assertEqual(result.mode, "RGB")
            self.assertGreater(result.getpixel((0, 0))[0], 200)

    def test_ico_exact_multi_sizes_and_transparency(self):
        source = self.image("透明.png", "RGBA", (35, 20), (255, 0, 0, 125))
        for sizes in ((128,), ICO_SIZES):
            with self.subTest(sizes=sizes), Image.open(self.convert(source, "ICO", icon_sizes=sizes)) as icon:
                self.assertEqual(icon.ico.sizes(), {(size, size) for size in sizes})
                self.assertEqual(icon.convert("RGBA").getpixel((0, 0))[3], 0)
        for background in (0, 255):
            transparent = self.image("無色.png", "RGBA", color=(255, 0, 0, 0))
            with Image.open(self.convert(transparent, "JPG", background=background)) as jpg:
                self.assertEqual(jpg.getpixel((10, 10)), (background,) * 3)
        for format in ("PNG", "WebP", "TIFF", "HEIC"):
            with self.subTest(format=format), Image.open(self.convert(source, format)) as output:
                self.assertTrue(output.has_transparency_data)
                self.assertLessEqual(abs(output.convert("RGBA").getpixel((10, 10))[3] - 125), 2)

    def test_orientation_exif_and_icc(self):
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        exif = Image.Exif()
        exif[274], exif[271] = 6, "EXIF test"
        source = self.image("相機.jpg", color=(0, 30, 220), exif=exif, icc_profile=profile)
        for format in ("JPG", "PNG", "WebP", "TIFF", "HEIC"):
            with self.subTest(format=format):
                output = self.convert(source, format)
                with Image.open(output) as image:
                    self.assertEqual(image.size, (46, 82))
                    self.assertEqual(image.getexif()[271], "EXIF test")
                    self.assertIn(image.getexif().get(274), (None, 1))
                    self.assertEqual(image.info["icc_profile"], profile)
                with Image.open(self.convert(source, format, keep_exif=False)) as cleaned:
                    self.assertNotIn(271, cleaned.getexif())
                    self.assertEqual(cleaned.info["icc_profile"], profile)
        with Image.open(self.convert(source, "PNG", auto_orient=False)) as unrotated:
            self.assertEqual(unrotated.size, (82, 46))
            self.assertEqual(unrotated.getexif()[274], 6)

    def test_tiff_roundtrip_and_exif_removal(self):
        exif = Image.Exif()
        exif[271], exif[274] = "TIFF test", 6
        source = self.image("相機.tiff", color=(180, 100, 30), exif=exif)
        with Image.open(self.convert(source, "TIFF")) as copy:
            self.assertEqual(copy.size, (46, 82))
            self.assertEqual(copy.getexif()[271], "TIFF test")
        with Image.open(self.convert(source, "TIFF", keep_exif=False)) as copy:
            self.assertNotIn(271, copy.getexif())
        with Image.open(self.convert(source, "PNG", keep_exif=False, auto_orient=False)) as copy:
            self.assertEqual(copy.size, (82, 46))

    def test_chinese_paths_and_collisions_preserve_inputs(self):
        source = self.image("一 張（新）.png", color="#885511")
        original = source.read_bytes()
        occupied = source.with_suffix(".jpg")
        occupied.write_bytes(b"preserve me")
        with ThreadPoolExecutor(max_workers=2) as pool:
            options = ConversionOptions("JPG")
            results = list(pool.map(lambda _: convert_image(source, options), range(2)))
        self.assertEqual({result.output.name for result in results}, {"一 張（新）_1.jpg", "一 張（新）_2.jpg"})
        same = convert_image(source, ConversionOptions("PNG"))
        self.assertEqual(same.output.name, "一 張（新）_1.png")
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(occupied.read_bytes(), b"preserve me")

    def test_bad_image_and_partial_file_cleanup(self):
        broken = self.root / "損毀.png"
        broken.write_bytes(b"not an image")
        result = convert_image(broken, ConversionOptions("JPG", self.output))
        self.assertEqual(result.status, "failed")
        self.assertIn("檔案可能已損毀", result.message)

        def bad_write(stream):
            stream.write(b"partial")
            raise OSError("encoder failed")

        with self.assertRaises(OSError):
            save_unique(self.output, "failure", ".jpg", bad_write, lambda: None)
        source = self.image("有效.png")
        with patch("app.core.conversion.Image.Image.save", side_effect=bad_encoder):
            result = convert_image(source, ConversionOptions("JPG", self.output))
        self.assertEqual(result.status, "failed")
        self.assertEqual(list(self.output.iterdir()), [])

    def test_hdr_refusal_and_full_range_16_bit_gray_conversion(self):
        high = self.image("高位元.png", mode="I;16", color=1000)
        chunks = PngImagePlugin.PngInfo()
        chunks.add(b"cICP", bytes((9, 16, 0, 1)))
        hdr = self.image("HDR.png", pnginfo=chunks)
        self.assertIn(b"cICP", hdr.read_bytes())
        for path, reason in ((high, "高位元"), (hdr, "HDR")):
            with self.subTest(path=path.name):
                result = convert_image(path, ConversionOptions("PNG", self.output))
                self.assertEqual(result.status, "skipped", result)
                self.assertIn(reason, result.message)
        self.assertEqual(list(self.output.iterdir()), [])
        hdr_result = convert_image(hdr, ConversionOptions("PNG", self.output, allow_16bit=True))
        self.assertEqual(hdr_result.status, "skipped")
        gradient = self.root / "漸層.png"
        with Image.new("I;16", (4, 1)) as gray:
            for x, value in enumerate((0, 257, 32768, 65535)):
                gray.putpixel((x, 0), value)
            gray.save(gradient)
        with Image.open(self.convert(gradient, "PNG", allow_16bit=True)) as output:
            self.assertEqual(output.mode, "L")
            self.assertEqual([output.getpixel((x, 0)) for x in range(4)], [0, 1, 128, 255])

    def test_select_all_or_one_tiff_and_animation_frames(self):
        for suffix in ("tiff", "webp", "gif", "png"):
            with self.subTest(suffix=suffix):
                path = self.root / f"影格_{suffix}.{suffix}"
                animation = {"duration": 150} if suffix != "tiff" else {}
                if suffix == "webp":
                    animation["lossless"] = True
                with Image.new("RGB", (80, 40), "blue") as first, Image.new("RGB", (80, 40), "red") as second:
                    first.save(path, save_all=True, append_images=[second], **animation)
                with Image.open(self.convert(path, "PNG", frames="index", frame_index=2)) as second:
                    self.assertEqual(second.getpixel((10, 10)), (255, 0, 0))
                result = convert_image(path, ConversionOptions("PNG", self.output, frames="all"))
                self.assertEqual(result.output_count, 2)
                for index, color in enumerate(((0, 0, 255), (255, 0, 0)), 1):
                    with Image.open(self.output / f"{path.stem}_{index}.png") as image:
                        self.assertEqual(image.getpixel((10, 10)), color)
                bad = convert_image(path, ConversionOptions("PNG", self.output, frames="index", frame_index=8))
                self.assertEqual(bad.status, "failed")

    def test_select_ico_size_and_heif_primary(self):
        ico = self.image("多尺寸.ico", size=(128, 128), sizes=[(48, 48), (128, 128)])
        for requested, expected in ((48, 48), (0, 128)):
            with Image.open(self.convert(ico, "PNG", input_icon_size=requested)) as result:
                self.assertEqual(result.size, (expected, expected))
        heic = self.root / "主影像不是第一張.heic"
        with Image.new("RGB", (64, 32), "blue") as first, Image.new("RGB", (48, 80), "red") as primary:
            first.save(heic, format="HEIF", save_all=True, append_images=[primary], primary_index=1)
        with Image.open(self.convert(heic, "PNG")) as result:
            self.assertEqual(result.size, (48, 80))
        with Image.open(self.convert(heic, "PNG", frames="index", frame_index=1)) as result:
            self.assertEqual(result.size, (64, 32))

    def test_cancel_after_encoding_leaves_no_files(self):
        source = self.image("取消.png")
        original_save = Image.Image.save
        cancelled = False

        def save_then_cancel(image, stream, *args, **kwargs):
            nonlocal cancelled
            original_save(image, stream, *args, **kwargs)
            cancelled = True

        with patch.object(Image.Image, "save", save_then_cancel):
            result = convert_image(source, ConversionOptions("JPG", self.output), lambda: cancelled)
        self.assertEqual(result.status, "skipped")
        self.assertEqual(list(self.output.iterdir()), [])


def bad_encoder(_stream, **_options):
    raise OSError("simulated encoder error")
