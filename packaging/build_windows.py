"""Build the Windows source distribution without local environments or user files."""
from pathlib import Path
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
FILES = {
    "main.py", "install.bat", "start.bat", "start.vbs", "scripts/create_shortcut.ps1",
    "requirements.txt", "requirements-animation.txt", "README.md", "CHANGELOG.md",
    "docs/animation-ui.md", "docs/animation-core.md",
    "docs/mineru-engine.md", "docs/mineru-dependencies.md", "docs/MinerU-4.4.6-LICENSE.md",
    "docs/mineru-win-py311.lock", "docs/pdf-release.md",
    "app/core/pdf_engine.py", "app/core/pdf_runtime.py", "app/core/pdf_models.json",
    "app/core/pdf_setup.py", "app/ui/pages/pdf_page.py", "app/ui/pages/pdf_manager.py",
    "app/workers/pdf_worker.py", "app/workers/pdf_local.yaml",
}


def build():
    # Only package application code and artwork in the index, plus the explicit PDF files.
    tracked = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "app", "assets/icons", "assets/styles"], cwd=ROOT
    ).decode("utf8").split("\0")
    files = FILES | {f for f in tracked if f.endswith((".py", ".svg", ".png", ".ico", ".qss"))}
    for name in files:
        path = ROOT / name
        if not path.is_file() or path.resolve() != path:
            raise ValueError(f"Missing or redirected file: {name}")
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    output = dist / "Image Toolbox Windows x64.zip"
    counter = 1
    while output.exists():
        counter += 1
        output = dist / f"Image Toolbox Windows x64 ({counter}).zip"
    with ZipFile(output, "x", compression=ZIP_DEFLATED) as package:
        for name in sorted(files):
            package.write(ROOT / name, "Image Toolbox/" + name)
    print(output)


if __name__ == "__main__":
    build()
