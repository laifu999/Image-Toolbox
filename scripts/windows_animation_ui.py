"""Measure the animation page on Windows with one fixed, real video."""

import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, process_time, sleep

from windows_baseline import ROOT, process_memory


def wait_for(predicate, description, timeout=45):
    from PySide6.QtWidgets import QApplication

    deadline = perf_counter() + timeout
    while not predicate():
        if perf_counter() >= deadline:
            raise RuntimeError(f"Timed out waiting for {description}")
        QApplication.processEvents()
        sleep(.002)


def measure_idle():
    from PySide6.QtCore import QEventLoop, QTimer

    loop = QEventLoop()
    start, cpu = perf_counter(), process_time()
    QTimer.singleShot(1500, loop.quit)
    loop.exec()
    seconds = perf_counter() - start
    working, private = process_memory()
    return {
        "cpu_pct_one_core": 100 * (process_time() - cpu) / seconds,
        "working_set_mib": working,
        "private_commit_mib": private,
    }


def worker(clip, directory):
    sys.path.insert(0, str(ROOT))
    from PySide6.QtWidgets import QApplication
    from app.application import configure_application
    from app.config.settings import Settings
    from app.ui.main_window import MainWindow

    app = QApplication([])
    if app.platformName() != "offscreen":
        raise RuntimeError("An offscreen Qt platform is required.")
    configure_application(app)
    window = MainWindow(Settings(directory / "settings.ini"))
    window.show()
    app.processEvents()
    try:
        rows = {"image_only": measure_idle()}
        if "av" in sys.modules or "numpy" in sys.modules:
            raise RuntimeError("Optional codecs were imported before visiting the page.")
        start = perf_counter()
        window.navigate("animation")
        app.processEvents()
        page = window.animation_page
        if page.dependency_error or "av" in sys.modules or "numpy" in sys.modules or page.service is not None:
            raise RuntimeError("Entering the blank page must not start the media service.")
        rows["enter_page_ms"] = (perf_counter() - start) * 1000
        rows["empty_animation"] = measure_idle()
        start = perf_counter()
        if not page.load_source(clip):
            raise RuntimeError("The fixed clip could not be opened.")
        wait_for(lambda: page.state.loaded and page.preview.views[0].item is not None and
                 bool(page.timeline.canvas.frames) and not page.busy, "original preview and thumbnails")
        rows["open_to_preview_ms"] = (perf_counter() - start) * 1000
        rows["loaded_source"] = measure_idle()

        format_field = page.parameters.fields["format"]
        failures = []
        page.service.events.failed.connect(failures.append)
        page.output.folder.setText(str(directory))
        for fmt in ("GIF", "APNG", "WebP"):
            format_field.setCurrentIndex(format_field.findData(fmt))
            page.output.name.setText(fmt)
            previous = page.artifact
            start = perf_counter()
            if not page.start_job(False):
                raise RuntimeError(f"Cannot encode {fmt} preview.")
            wait_for(lambda: page.artifact is not previous or failures, f"{fmt} encoding")
            rows[f"{fmt}_preview_s"] = perf_counter() - start
            wait_for(lambda: not page.busy, f"{fmt} encoder to release the job")
            if failures or page.artifact is None or page.stale or page.artifact.result["frames"] != 60:
                result = None if page.artifact is None else page.artifact.result
                raise RuntimeError(f"{fmt} preview was not validated: {failures or result}")
            previous = page.artifact
            start = perf_counter()
            if not page.start_job(True):
                raise RuntimeError(f"Cannot export {fmt}.")
            wait_for(lambda: page.artifact is not previous or failures, f"{fmt} export")
            rows[f"{fmt}_reused_export_s"] = perf_counter() - start
            wait_for(lambda: not page.busy, f"{fmt} exporter to release the job")
            if failures or not page.artifact.result["reused"] or not page.export_path.is_file():
                raise RuntimeError(f"{fmt} output was not exported from the verified snapshot: {failures}")

        session = page.service.session
        start = perf_counter()
        window.navigate("convert")
        wait_for(lambda: page.disposing is None, "video session cleanup")
        if session.exists() or any(view.item is not None for view in page.preview.views):
            raise RuntimeError("Video scratch files or frames were retained.")
        rows["release_ms"] = (perf_counter() - start) * 1000
        rows["after_release"] = measure_idle()
        return rows
    finally:
        window.close()
        wait_for(lambda: not window.isVisible(), "window close")


def flatten(row):
    for key, value in row.items():
        if isinstance(value, dict):
            for name, metric in value.items():
                yield f"{key}.{name}", metric
        else:
            yield key, value


def report(runs):
    sys.path.insert(0, str(ROOT))
    from app.animation.dependencies import executable

    env = os.environ.copy()
    env.update(QT_QPA_PLATFORM="offscreen:configfile=tests/offscreen.json", QT_SCALE_FACTOR="1",
               QT_FONT_DPI="96", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    for name in ("QT_SCREEN_SCALE_FACTORS", "QT_AUTO_SCREEN_SCALE_FACTOR"):
        env.pop(name, None)
    rows = []
    with TemporaryDirectory(prefix="image-toolbox-animation-ui-") as temp:
        root = Path(temp)
        clip = root / "motion.mp4"
        subprocess.run([executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=320x180:rate=30", "-frames:v", "60", "-threads", "1",
                        "-c:v", "mpeg4", "-q:v", "3", str(clip)],
                       cwd=ROOT, check=True, timeout=45, creationflags=subprocess.CREATE_NO_WINDOW)
        with clip.open("rb") as source:
            digest = file_digest(source, "sha256").hexdigest()
        for index in range(runs):
            scratch = root / f"iteration-{index + 1}"
            scratch.mkdir()
            env.update(TMP=str(scratch), TEMP=str(scratch))
            process = subprocess.run([sys.executable, "-B", __file__, "--worker", str(clip), str(scratch)],
                                     cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                                     errors="replace", timeout=180, creationflags=subprocess.CREATE_NO_WINDOW)
            if process.returncode:
                raise RuntimeError(process.stderr)
            rows.append(json.loads(process.stdout))
            print(f"Completed animation run {index + 1}/{runs}", file=sys.stderr, flush=True)

    samples = {}
    for row in rows:
        for key, value in flatten(row):
            samples.setdefault(key, []).append(value)
    return {
        "git_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "corpus": {"sha256": digest, "size": "320x180", "fps": 30, "frames": 60},
        "runs": rows,
        "summary": {key: {"median": median(values), "min": min(values), "max": max(values)}
                    for key, values in samples.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--worker", nargs=2, type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if sys.platform != "win32" or args.runs < 1:
        parser.error("Windows and a positive run count are required.")
    result = worker(*args.worker) if args.worker else report(args.runs)
    output = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
