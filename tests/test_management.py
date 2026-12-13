import hashlib
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image, ImageCms, ImageOps, PngImagePlugin
from PIL.TiffImagePlugin import IFDRational

from app.core.codecs import read_codecs
from app.core.errors import ProcessingFailure
from app.core.image_info import NO_DATA, read_image_information
from app.core.metadata import MetadataOptions, clean_metadata
from app.core.metadata_containers import metadata_kind, read_chunks
from app.core.paths import move_new
from app.core.rename import RenameItem, RenameRules, run_rename, undo_rename


class ManagementTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "繁中 & 空格"
        self.root.mkdir()
        self.profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()

    def photo(self, name, codec=None, orientation=1, with_exif=True, xmp=False):
        path = self.root / name
        exif = Image.Exif()
        exif[271], exif[272], exif[274] = "Maker", "Model", orientation
        exif[34665] = {36867: "2025:08:17 09:12:33", 42036: "Prime 35", 34855: 160,
                       33437: IFDRational(28, 10), 33434: IFDRational(1, 200), 37386: IFDRational(35),
                       37380: IFDRational(-2, 3)}
        exif[34853] = {1: "N", 2: (IFDRational(25), IFDRational(30), IFDRational(0)),
                       3: "W", 4: (IFDRational(121), IFDRational(0), IFDRational(0))}
        options = {"icc_profile": self.profile}
        if with_exif:
            options["exif"] = exif.tobytes()
        if xmp:
            packet = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/" xmlns:exif="http://ns.adobe.com/exif/1.0/" '
                      b'xmlns:tiff="http://ns.adobe.com/tiff/1.0/"><item exif:GPSLatitude="25.5" '
                      b'exif:GPSLongitude="-121" tiff:Model="Model" title="keep"/></x:xmpmeta>')
            if path.suffix.lower() == ".png":
                info = PngImagePlugin.PngInfo()
                info.add_itxt("XML:com.adobe.xmp", packet.decode("utf-8"), zip=True)
                options["pnginfo"] = info
            else:
                options["xmp"] = packet
        read_codecs()
        with Image.new("RGB", (80, 48), "#2d78b4") as image:
            image.paste((208, 18, 14), (0, 0, 28, 18))
            image.paste((20, 190, 44), (56, 0, 80, 22))
            image.save(path, format=codec, **options)
        return path

    def test_combined_name_rules_date_extensions_and_numbering(self):
        rules = RenameRules("前_", "_後", "{name}_{date}_{number}", "原稿", "照片", "（副本）",
                            True, True, 10, 7, 4, "lower")
        self.assertEqual(rules.name_for(Path("臺灣 原稿（副本）.JPG"), 2, datetime(2025, 8, 17, 9, 12, 33)),
                         "前_臺灣 照片_20250817_091233_0024_後.jpg")
        self.assertEqual(RenameRules(template="新名稱", extension_case="upper").name_for(Path("來源.png"), 0),
                         "新名稱.PNG")
        with self.assertRaises(ProcessingFailure):
            rules.name_for(Path("無日期.jpg"), 0)
        for value in ("CON", "COM¹", "a.", "b ", '無效/字元', "無\x03效", "𠀋" * 130, "AUX.log"):
            with self.subTest(name=value), self.assertRaises(ProcessingFailure):
                RenameRules(template=value).name_for(Path("來源.png"), 0)

    def test_copy_bytes_collision_and_undo_guard(self):
        source = self.photo("貓 雜誌.JPG")
        original = hashlib.sha256(source.read_bytes()).digest()
        target = self.root / "副本 & 1.JPG"
        result = run_rename((RenameItem(source, target),), True)
        self.assertEqual(result.status, "success")
        self.assertEqual(hashlib.sha256(target.read_bytes()).digest(), original)
        self.assertEqual(run_rename((RenameItem(source, target),), True).status, "failed")
        self.assertEqual(undo_rename(result.journal).status, "success")
        self.assertFalse(target.exists())
        result = run_rename((RenameItem(source, target),), True)
        target.write_bytes(b"new user content")
        self.assertEqual(undo_rename(result.journal).status, "failed")
        self.assertEqual(target.read_bytes(), b"new user content")
        self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), original)

    def test_three_way_cycle_case_only_rename_and_undo(self):
        paths = [self.photo(f"圖 {i}.png", orientation=i) for i in (1, 2, 3)]
        data = [path.read_bytes() for path in paths]
        plan = tuple(RenameItem(path, paths[(index + 1) % 3]) for index, path in enumerate(paths))
        result = run_rename(plan, False)
        self.assertEqual(result.status, "success")
        self.assertEqual([path.read_bytes() for path in paths], [data[2], *data[:2]])
        self.assertEqual(undo_rename(result.journal).status, "success")
        self.assertEqual([path.read_bytes() for path in paths], data)
        uppercase = paths[0].with_suffix(".PNG")
        result = run_rename((RenameItem(paths[0], uppercase),), False)
        self.assertEqual(result.status, "success")
        self.assertIn(uppercase.name, {path.name for path in self.root.iterdir()})
        self.assertEqual(undo_rename(result.journal).status, "success")

    def test_batch_failure_rolls_back_and_cancellation_reverses_staging(self):
        a, b = self.photo("a.png"), self.photo("b.png", orientation=2)
        original = a.read_bytes(), b.read_bytes()
        plan = (RenameItem(a, b), RenameItem(b, a))
        calls = 0

        def fail_fourth(source, target):
            nonlocal calls
            calls += 1
            if calls == 4:
                raise PermissionError(13, "simulated locked target")
            move_new(source, target)

        with patch("app.core.rename.move_new", side_effect=fail_fourth):
            result = run_rename(plan, False)
        self.assertEqual(result.status, "failed")
        self.assertEqual((a.read_bytes(), b.read_bytes()), original)
        self.assertFalse(list(self.root.glob(".image-toolbox-rename-*")))
        cancelled = False

        def stop_after_first(_done, _total):
            nonlocal cancelled
            cancelled = True

        result = run_rename(plan, False, lambda: cancelled, stop_after_first)
        self.assertEqual(result.status, "skipped")
        self.assertEqual((a.read_bytes(), b.read_bytes()), original)

    def test_image_info_by_actual_format_and_camera_metadata(self):
        for codec, suffix in (("JPEG", "png"), ("PNG", "png"), ("WEBP", "webp"), ("HEIF", "heic"), ("TIFF", "tiff")):
            with self.subTest(codec=codec):
                path = self.photo(f"{codec}.{suffix}", codec)
                result = read_image_information(path)
                self.assertFalse(result.error, result)
                self.assertEqual(result.values["format"], codec)
                self.assertEqual(result.values["pixels"], "3,840")
                self.assertEqual(result.values["ratio"], "5:3")
                self.assertEqual(result.values["model"], "Model")
                self.assertEqual(result.values["lens"], "Prime 35")
                self.assertEqual(result.values["gps"], "25.500000, -121.000000")
                self.assertEqual(result.values["shutter"], "1/200 秒")
                self.assertEqual(result.values["aperture"], "f/2.8")
                self.assertEqual(result.date_taken, datetime(2025, 8, 17, 9, 12, 33))
                self.assertIn("sRGB", result.values["icc"])
        absent = read_image_information(self.photo("無 EXIF.jpg", with_exif=False))
        self.assertEqual(absent.values["date"], NO_DATA)
        self.assertEqual(absent.values["gps"], NO_DATA)
        self.assertEqual(absent.values["orientation"], NO_DATA)
        self.assertEqual(absent.values["dpi"], NO_DATA)

    def test_selective_gps_and_camera_preserve_compressed_payload_and_icc(self):
        for codec, extension in (("JPEG", "jpg"), ("PNG", "png"), ("WEBP", "webp")):
            with self.subTest(codec=codec):
                source = self.photo(f"位置.{extension}", codec, xmp=True)
                original = source.read_bytes()
                gps = clean_metadata(source, MetadataOptions())
                self.assertEqual(gps.status, "success", gps)
                processed = gps.output.read_bytes()
                self.assertEqual([c for c in read_chunks(original, codec) if not metadata_kind(codec, c)],
                                 [c for c in read_chunks(processed, codec) if not metadata_kind(codec, c)])
                with Image.open(gps.output) as output:
                    self.assertNotIn(34853, output.getexif())
                    self.assertEqual(output.getexif()[272], "Model")
                    self.assertEqual(output.info["icc_profile"], self.profile)
                    output.load()
                    xmp = output.info.get("xmp") or output.info["XML:com.adobe.xmp"]
                    self.assertNotIn(b"GPSLatitude", xmp if isinstance(xmp, bytes) else xmp.encode())
                camera = clean_metadata(source, MetadataOptions(scope="camera"))
                self.assertEqual(camera.status, "success")
                info = read_image_information(camera.output)
                self.assertEqual(info.values["model"], NO_DATA)
                self.assertEqual(info.values["lens"], NO_DATA)
                self.assertEqual(info.values["gps"], "25.500000, -121.000000")
                self.assertEqual(source.read_bytes(), original)

    def test_exif_orientation_reencoding_is_explicit_and_verifiable(self):
        for codec, extension in (("JPEG", "jpg"), ("PNG", "png"), ("WEBP", "webp")):
            with self.subTest(codec=codec):
                source = self.photo(f"方向.{extension}", codec, orientation=6)
                before = source.read_bytes()
                blocked = clean_metadata(source, MetadataOptions(scope="all"))
                self.assertEqual(blocked.status, "skipped")
                self.assertIn("方向", blocked.message)
                cleaned = clean_metadata(source, MetadataOptions(scope="all", allow_reencode=True))
                self.assertEqual(cleaned.status, "success", cleaned)
                with Image.open(source) as image, ImageOps.exif_transpose(image) as upright, Image.open(cleaned.output) as output:
                    self.assertEqual(output.size, upright.size)
                    self.assertFalse(output.getexif())
                    self.assertEqual(output.info["icc_profile"], self.profile)
                    if codec != "JPEG":
                        self.assertEqual(output.tobytes(), upright.tobytes())
                    else:
                        self.assertIn("有損", cleaned.message)
                        self.assertGreater(output.getpixel((38, 8))[0], 170)
                self.assertEqual(source.read_bytes(), before)

    def test_strip_other_metadata_icc_and_same_name_protection(self):
        source = self.photo("中繼.jpg", xmp=True)
        occupied = self.root / "中繼_1.jpg"
        occupied.write_bytes(b"preserve")
        result = clean_metadata(source, MetadataOptions(scope="all", remove_other=True, keep_icc=False))
        self.assertEqual(result.status, "success", result)
        self.assertEqual(result.output.name, "中繼_2.jpg")
        self.assertEqual(occupied.read_bytes(), b"preserve")
        with Image.open(result.output) as edited:
            self.assertFalse(edited.getexif())
            self.assertNotIn("icc_profile", edited.info)
            self.assertNotIn("xmp", edited.info)

    def test_metadata_cancellation_does_not_publish_or_change_source(self):
        source = self.photo("待取消.png")
        original = source.read_bytes()
        calls = 0

        def cancel_during_staging():
            nonlocal calls
            calls += 1
            return calls >= 3

        outcome = clean_metadata(source, MetadataOptions(), cancel_during_staging)
        self.assertEqual(outcome.status, "skipped")
        self.assertEqual(list(self.root.iterdir()), [source])
        self.assertEqual(source.read_bytes(), original)
