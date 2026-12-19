"""Run only in the isolated MinerU environment."""
import ctypes
import json
import os
import re
import sys
from importlib.metadata import version
from io import BytesIO
from pathlib import Path, PurePosixPath
from urllib.parse import unquote
from zipfile import ZipFile, ZIP_DEFLATED


def isolate_process_tree():
    """Terminate descendants with the worker, including during application shutdown."""
    if os.name != "nt":
        os.setsid()
        return
    from ctypes import wintypes as wt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenJobObjectW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
    kernel.OpenJobObjectW.restype = wt.HANDLE
    kernel.GetCurrentProcess.restype = wt.HANDLE
    kernel.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    # Join from the actual interpreter, not the Windows venv launcher.
    job = kernel.OpenJobObjectW(1, False, os.environ["ITB_PDF_JOB"])
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(job)


def preview(source, number):
    import pypdfium2 as pdfium

    with pdfium.PdfDocument(source) as doc:
        if not 1 <= number <= len(doc):
            raise ValueError("頁碼超出範圍")
        page = doc[number - 1]
        bitmap = page.render(scale=1440 / max(page.get_size()))
        print(len(doc), flush=True)
        bitmap.to_pil().save(sys.stdout.buffer, format="PNG")


def check_pages(source, pages):
    import pypdfium2 as pdfium

    with source.open("rb") as stream:
        if b"%PDF-" not in stream.read(1024):
            raise ValueError("無法辨識 PDF 檔案")
    with pdfium.PdfDocument(source) as doc:
        count = len(doc)
    if not count:
        raise ValueError("PDF 沒有頁面")
    if pages:
        first, _, last = pages.partition("-")
        if not 1 <= int(first) <= int(last or first) <= count:
            raise ValueError(f"指定頁碼 {pages} 超出範圍，這份 PDF 共 {count} 頁")
    print(f"PDF_PAGES={count}")


def without_images(middle):
    from bs4 import BeautifulSoup
    from docvortex.content.tree import iter_image_payloads

    for page in middle.pages:
        for block in page.blocks:
            for image in iter_image_payloads(block):
                image.image_path = image.image_url = image.image_base64 = None
                content = getattr(image, "content", None)
                if isinstance(content, str) and re.search(r"<img\b", content, re.I):
                    html = BeautifulSoup(content, "html.parser")
                    for tag in html.find_all("img"):
                        tag.decompose()
                    image.content = str(html)


def encode_image(data, image_format):
    from PIL import Image

    fmt = image_format.upper()
    with Image.open(BytesIO(data)) as source:
        source.load()
        if source.format == fmt:
            return data
        rgba = source.convert("RGBA")
        output = BytesIO()
        if fmt == "JPEG":
            rgb = Image.new("RGB", source.size, "white")
            rgb.paste(rgba, mask=rgba.getchannel("A"))
            rgb.save(output, fmt, quality=95, subsampling=0)
        elif fmt == "WEBP":
            rgba.save(output, fmt, lossless=True)
        else:
            rgba.save(output, fmt)
        output.seek(0)
        with Image.open(output) as check:
            check.load()
            if check.format != fmt or check.size != source.size:
                raise ValueError("圖片轉換後格式或尺寸不符")
        return output.getvalue()


def convert_assets(middle, assets, image_format):
    from docvortex.assets import AssetStore
    from docvortex.content.tree import iter_image_payloads
    from docvortex.export._images import _rewrite_markup_sources

    suffix = {"PNG": ".png", "JPEG": ".jpg", "WebP": ".webp"}[image_format]
    converted = AssetStore()
    paths = {}
    occupied = set()
    for key, data in assets.items():
        old = PurePosixPath(key)
        if old.parent != PurePosixPath("images") or old.name.startswith("."):
            continue
        if old.name.casefold() in {"desktop.ini", "thumbs.db", "ehthumbs.db"}:
            continue
        new = old.with_suffix(suffix)
        index = 1
        while str(new).casefold() in occupied:
            index += 1
            new = old.with_name(f"{old.stem}_{index}{suffix}")
        occupied.add(str(new).casefold())
        converted.add(str(new), encode_image(data, image_format))
        paths[key] = str(new)

    # Update the export copy before rendering. Never replace matching text in prose or code.
    for page in middle.pages:
        for block in page.blocks:
            for image in iter_image_payloads(block):
                if image.image_path in paths:
                    image.image_path = paths[image.image_path]
                content = getattr(image, "content", None)
                if isinstance(content, str) and "<img" in content.lower():
                    image.content = _rewrite_markup_sources(
                        content, lambda src, _: paths.get(unquote(src))
                    )
    return converted


def export(result, target, name, fmt, keep, image_format="PNG"):
    from docvortex.export import materialize_middle, validate_materialized_assets
    from mineru.parser.base import ParseResult

    middle, assets = materialize_middle(result.middle_json)
    if keep:
        converted = convert_assets(middle, assets, image_format)
        validate_materialized_assets(middle, converted)
        assets = converted
    else:
        without_images(middle)
        assets = {}
        validate_materialized_assets(middle, assets)
    exported = ParseResult(middle_json=middle)
    if fmt == "json":
        content = exported.to_json()
    else:
        content = exported.markdown(image_renderer=None if keep else lambda _: "")
    if not content.strip():
        raise ValueError("沒有可輸出的內容，請檢查頁碼或保留圖片資源")
    for key in assets:
        if not (target / key).resolve().is_relative_to((target / "images").resolve()):
            raise ValueError("圖片路徑超出 images 資料夾")
    if fmt == "zip":
        with ZipFile(target / (name + ".zip"), "x", compression=ZIP_DEFLATED) as archive:
            archive.writestr(name + ".md", content)
            for key, data in assets.items():
                archive.writestr(key, data)
    else:
        if keep:
            (target / "images").mkdir()
        for key, data in assets.items():
            path = target / key
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(data)
        (target / (name + "." + fmt)).write_text(content, encoding="utf-8")
    print(f"{len(result.pages)} 頁 · {len(assets)} 個圖片資源")


def resolve_device(device):
    from mineru.config import get_config
    from mineru.model.runtime.device_state import resolve_runtime_device

    config = get_config()
    if (config.model.source != "local" or config.model.vlm.server_url
            or config.llm_aided.features.title_leveling or config.llm_aided.features.cross_page_table_cell_merge):
        raise RuntimeError("設定未限定本機解析，已停止")
    if config.model.onnx_device != device:
        raise RuntimeError("無法套用指定的運算裝置")
    route = resolve_runtime_device(allow_download=False)
    if device != "auto" and route.device != device:
        raise RuntimeError(f"無法使用 {device.upper()}，請改選其他裝置（{route.selection.reason}）")
    adapter = getattr(route.selection, "adapter", None)
    print("ITB_DEVICE=" + route.device.upper() + " " + getattr(adapter, "name", ""), flush=True)
    return route


def probe_device(device):
    from tempfile import TemporaryDirectory
    from shutil import copyfile

    with TemporaryDirectory() as tmp:
        config = copyfile(os.environ["MINERU_CONFIG"], Path(tmp) / "local.yaml")
        os.environ["MINERU_CONFIG"] = str(config)
        os.environ["MINERU_MODEL_ONNX_DEVICE"] = device
        resolve_device(device)


def parse(source, target, options):
    if version("mineru") != "4.4.6":
        raise RuntimeError("需要 MinerU 4.4.6")
    check_pages(source, options["pages"])
    from mineru.config import VlmConfig
    from mineru.parser import parse as local_parse
    from loguru import logger

    device = options["device"]
    route = resolve_device(device)
    fallback = []
    if device == "gpu":
        logger.add(lambda msg: fallback.append(str(msg)), level="WARNING",
                   filter=lambda r: "using cpu" in r["message"].lower())
    result = local_parse(source, tier=options["tier"], page_range=options["pages"],
                         ocr_mode="ocr" if options["ocr"] else "auto",
                         vlm_config=VlmConfig(engine="llama-cpp"))
    if fallback:
        raise RuntimeError("GPU 初始化失敗，請改選 CPU 或自動選擇。 " + fallback[0])
    if not result.pages:
        raise ValueError("未取得任何頁面")
    mode = result.middle_json.extensions.get("mineru", {}).get("parse_mode")
    print(f"{options['tier']} · {route.device.upper()} · {options['format']} · parse_mode={mode}")
    if options["ocr"] and mode != "ocr":
        raise RuntimeError("MinerU 未確認使用強制 OCR，請檢查解析設定")
    export(result, target, options["output_name"], options["format"], options["images"], options["image_format"])


if __name__ == "__main__":
    if sys.argv[1] == "device":
        probe_device(sys.argv[2])
    elif sys.argv[1] == "preview":
        preview(Path(sys.argv[2]), int(sys.argv[3]))
    elif sys.argv[1] == "parse":
        isolate_process_tree()
        parse(Path(sys.argv[2]), Path(sys.argv[3]), json.loads(sys.argv[4]))
    else:
        sys.exit("未知操作")
