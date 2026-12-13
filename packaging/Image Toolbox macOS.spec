"""Build the local Apple Silicon app bundle on ARM64 macOS only."""

from pathlib import Path
import platform
import sys

from PyInstaller.utils.hooks import collect_dynamic_libs

if sys.platform != "darwin" or platform.machine() != "arm64" or sys.version_info[:2] != (3, 11):
    raise SystemExit("Build Image Toolbox.app using native ARM64 macOS and Python 3.11.")
if int(platform.mac_ver()[0].split(".")[0]) < 13:
    raise SystemExit("Image Toolbox.app requires macOS 13 or newer.")

root = Path(SPECPATH).resolve().parent
artwork = root / "assets" / "icons" / "icon.icns"
analysis = Analysis(
    [str(root / "main.py")],
    pathex=[str(root)],
    binaries=collect_dynamic_libs("pillow_heif"),
    datas=[(str(root / "assets"), "assets")],
    hiddenimports=["pillow_heif"],
    excludes=["app.integration.windows", "app.integration.explorer", "winreg"],
)
python_modules = PYZ(analysis.pure)
executable = EXE(
    python_modules,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="Image Toolbox",
    console=False,
    upx=False,
    target_arch="arm64",
)
distribution = COLLECT(executable, analysis.binaries, analysis.datas, upx=False, name="Image Toolbox")
app = BUNDLE(
    distribution,
    name="Image Toolbox.app",
    icon=str(artwork),
    bundle_identifier="com.imagetoolbox.desktop",
    version="1.0.0",
    info_plist={
        "CFBundleDisplayName": "Image Toolbox",
        "LSMinimumSystemVersion": "13.0",
        "NSHighResolutionCapable": True,
    },
)
