"""Build the Windows icon from the original, unmodified PNG."""

from pathlib import Path

from PIL import Image

SIZES = (16, 24, 32, 48, 64, 128, 256)
ICONS = Path(__file__).resolve().parents[1] / "assets" / "icons"


if __name__ == "__main__":
    with Image.open(ICONS / "icon.png") as original:
        original.convert("RGBA").save(
            ICONS / "icon.ico", format="ICO", sizes=[(size, size) for size in SIZES]
        )
