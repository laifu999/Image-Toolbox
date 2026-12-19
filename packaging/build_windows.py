"""Build the Windows source distribution without local environments or user files."""
from pathlib import Path
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
FILES = {
    "LICENSE", "SECURITY.md", "THIRD_PARTY_NOTICES.md", "requirements-animation-dev.txt",
    "assets/icons/check.svg", "assets/icons/down.svg", "assets/icons/up.svg",
    "assets/icons/icon.ico", "assets/icons/icon.png", "assets/styles/application.qss",
    "main.py", "install.bat", "start.bat", "start.vbs", "scripts/create_shortcut.ps1",
    "requirements.txt", "requirements-animation.txt", "README.md", "CHANGELOG.md",
    "docs/animation-ui.md", "docs/animation-core.md",
    "docs/mineru-engine.md", "docs/mineru-dependencies.md", "docs/MinerU-4.4.6-LICENSE.md",
    "docs/mineru-win-py311.lock", "docs/pdf-release.md",
    "app/core/pdf_engine.py", "app/core/pdf_runtime.py", "app/core/pdf_models.json",
    "app/core/pdf_setup.py", "app/ui/pages/pdf_page.py", "app/ui/pages/pdf_manager.py",
    "app/workers/pdf_worker.py", "app/workers/pdf_local.yaml",
}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def source_files(commit):
    # Read a single immutable tree. Never follow links or package working copies.
    files = {}
    for row in git("ls-tree", "-rz", commit).split(b"\0"):
        if not row:
            continue
        meta, raw_name = row.split(b"\t", 1)
        mode, kind, oid = meta.split()
        name = raw_name.decode("utf8")
        if name not in FILES and not (name.startswith("app/") and name.endswith(".py")):
            continue
        if kind != b"blob" or mode not in (b"100644", b"100755") or "\\" in name or ".." in name.split("/"):
            raise ValueError(f"Unsafe release entry: {name}")
        files[name] = oid.decode("ascii")
    missing = FILES - files.keys()
    if missing:
        raise ValueError(f"Missing release files: {sorted(missing)}")
    return files


def build():
    commit = git("rev-parse", "--verify", "HEAD").decode().strip()
    files = source_files(commit)
    print(f"Packaging committed source at {commit}")
    dist = ROOT / "dist"
    if dist.resolve() != dist:
        raise ValueError("Refusing redirected dist directory")
    dist.mkdir(exist_ok=True)
    output = dist / "Image Toolbox Windows x64.zip"
    counter = 1
    while output.exists():
        counter += 1
        output = dist / f"Image Toolbox Windows x64 ({counter}).zip"
    with ZipFile(output, "x", compression=ZIP_DEFLATED) as package:
        for name in sorted(files):
            data = git("cat-file", "blob", files[name])
            if name.endswith((".bat", ".vbs", ".ps1")):
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            package.writestr("Image Toolbox/" + name, data)
    print(output)


if __name__ == "__main__":
    build()
