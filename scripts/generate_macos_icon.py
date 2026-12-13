"""Generate the macOS ICNS from the shipped PNG without rewriting the PNG."""

from pathlib import Path

from PIL import Image, ImageOps

ICONS = Path(__file__).resolve().parents[1] / "assets" / "icons"


def main():
    with Image.open(ICONS / "icon.png") as original:
        image = ImageOps.pad(original.convert("RGBA"), (1024, 1024), Image.Resampling.LANCZOS)
        representations = [image.resize((size, size), Image.Resampling.LANCZOS)
                           for size in (32, 64, 128, 256, 512, 1024)]
        image.save(ICONS / "icon.icns", format="ICNS", append_images=representations)


if __name__ == "__main__":
    main()
