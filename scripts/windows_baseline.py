"""Measure the Windows image workflow through the offscreen application."""

import argparse
import ctypes
from ctypes import wintypes
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import random
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns, sleep
import traceback

ROOT = Path(__file__).resolve().parents[1]
PREVIEW_COUNT = 6
IMAGE_COUNT = 24
IDLE_MS = 5_000
MIB = 1024 ** 2


def make_corpus(folder):
    from PIL import Image, ImageDraw

    folder.mkdir()
    digest = hashlib.sha256()
    random_bytes = random.Random(110)
    for index in range(IMAGE_COUNT):
        size = (4000, 3000) if index < PREVIEW_COUNT else (1600, 1200)
        noise = Image.frombytes("L", (400, 300), random_bytes.randbytes(400 * 300))
        with noise, noise.resize(size, Image.Resampling.BICUBIC) as detail:
            image = detail.convert("RGB")
            draw = ImageDraw.Draw(image)
            draw.rectangle((size[0] // 8, size[1] // 4, size[0] // 2, size[1] // 2),
                           fill=(32 + index, 95, 170))
            draw.ellipse((size[0] // 2, size[1] // 4, size[0] * 7 // 8, size[1] * 7 // 8),
                         fill=(189, 160 - index, 67))
            path = folder / f"sample-{index:02}.jpg"
            image.save(path, "JPEG", quality=90)
            image.close()
            encoded = path.read_bytes()
            digest.update(path.name.encode("ascii"))
            digest.update(len(encoded).to_bytes(8, "big"))
            digest.update(encoded)
    return digest.hexdigest()


class ProcessMemory(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("page_faults", wintypes.DWORD),
        *[(name, ctypes.c_size_t) for name in (
            "peak_working_set", "working_set", "quota_peak_paged", "quota_paged",
            "quota_peak_nonpaged", "quota_nonpaged", "pagefile", "peak_pagefile", "private_commit",
        )],
    ]


def process_memory():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessMemory), wintypes.DWORD)
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    memory = ProcessMemory()
    memory.size = ctypes.sizeof(memory)
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(memory), memory.size):
        raise ctypes.WinError(ctypes.get_last_error())
    return memory.working_set / MIB, memory.private_commit / MIB


def run_worker(corpus, scratch):
    sys.path.insert(0, str(ROOT))
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication
    from app import application

    settings_class = application.Settings
    window_class = application.MainWindow
    application.Settings = lambda: settings_class(scratch / "benchmark-settings.ini")
    sys.argv = [str(ROOT / "main.py")]

    def wait_for(check, description):
        deadline = perf_counter_ns() + 90_000_000_000
        while not check():
            if perf_counter_ns() >= deadline:
                raise RuntimeError(f"Timed out waiting for {description}")
            QApplication.processEvents()
            sleep(0.002)

    def run_workload(window, first_event_ns, idle_cpu_start):
        try:
            idle_finished = perf_counter_ns()
            idle_cpu = 100 * (process_time_ns() - idle_cpu_start) / (idle_finished - first_event_ns)
            working_set, private_commit = process_memory()
            page = window.pages["convert"]

            start_import = perf_counter_ns()
            if page.files.import_files([str(corpus)]) != IMAGE_COUNT:
                raise RuntimeError("The full benchmark corpus was not imported")
            imported = perf_counter_ns()

            wait_for(lambda: not page.preview.canvas.image.isNull(), "the first source preview")
            first_preview = perf_counter_ns()
            entries = page.files.model.entries

            def preview_times(rows, expect_cached):
                timings = []
                for row in rows:
                    entry = entries[row]
                    if entry.path.name != f"sample-{row:02}.jpg":
                        raise RuntimeError("The corpus order changed")
                    cache = page.preview_cache
                    if (cache.key(entry.path) in cache.items) != expect_cached:
                        raise RuntimeError(f"Unexpected preview cache state: {entry.path.name}")
                    start = perf_counter_ns()
                    page.files.table.selectRow(row)
                    wait_for(lambda: page.preview.entry is entry and not page.preview.canvas.image.isNull(),
                             entry.path.name)
                    timings.append((perf_counter_ns() - start) / 1e6)
                return timings

            unseen = preview_times(range(1, PREVIEW_COUNT), expect_cached=False)
            cached = preview_times(range(PREVIEW_COUNT - 4, PREVIEW_COUNT), expect_cached=True)

            outputs = scratch / "webp"
            outputs.mkdir()
            page.output.set_path(str(outputs))
            page.parameters.set_values({"format": "WebP", "quality": 90})
            start = perf_counter_ns()
            page.start()
            if page.batch is None:
                raise RuntimeError("Image conversion did not start")
            wait_for(lambda: page.batch is None, "the image conversion batch")
            batch_seconds = (perf_counter_ns() - start) / 1e9
            if page.tallies != {"success": IMAGE_COUNT, "failed": 0, "skipped": 0}:
                raise RuntimeError(f"Unexpected batch result: {page.tallies}")
            if len(list(outputs.glob("*.webp"))) != IMAGE_COUNT:
                raise RuntimeError("Some batch outputs are missing")
            wait_for(lambda: not page.preview.result_canvas.image.isNull(), "the output preview")
            wait_for(lambda: not page.preview_active and not window.image_pool.activeThreadCount(),
                     "all background image jobs to stop")
            if not window.close():
                raise RuntimeError("The window did not accept closing")

            print(json.dumps({
                "first_event_ns": first_event_ns,
                "idle_seconds": (idle_finished - first_event_ns) / 1e9,
                "idle_cpu_pct_one_core": idle_cpu,
                "working_set_mib": working_set,
                "private_commit_mib": private_commit,
                "import_ms": (imported - start_import) / 1e6,
                "import_to_preview_ms": (first_preview - start_import) / 1e6,
                "new_12mp_previews_ms": unseen,
                "cached_12mp_previews_ms": cached,
                "batch_webp_s": batch_seconds,
            }), flush=True)
        except Exception:
            traceback.print_exc()
            QApplication.exit(1)

    def create_window(settings):
        window = window_class(settings)

        def first_event():
            if QApplication.platformName() != "offscreen":
                QApplication.exit(1)
                return
            first_event_ns = perf_counter_ns()
            idle_cpu_start = process_time_ns()
            timer = QTimer(window)
            timer.setTimerType(Qt.TimerType.PreciseTimer)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: run_workload(window, first_event_ns, idle_cpu_start))
            timer.start(IDLE_MS)

        QTimer.singleShot(0, first_event)
        return window

    application.MainWindow = create_window
    return application.run()


def measure(repeats):
    env = os.environ.copy()
    env.update(QT_QPA_PLATFORM="offscreen:configfile=tests/offscreen.json", QT_SCALE_FACTOR="1",
               QT_FONT_DPI="96", PYTHONDONTWRITEBYTECODE="1")
    for name in ("QT_SCREEN_SCALE_FACTORS", "QT_AUTO_SCREEN_SCALE_FACTOR"):
        env.pop(name, None)
    script = str(Path(__file__).resolve())
    runs = []
    with TemporaryDirectory(prefix="image-toolbox-baseline-") as folder:
        root = Path(folder)
        corpus = root / "jpeg"
        digest = make_corpus(corpus)
        for index in range(repeats):
            scratch = root / f"iteration-{index + 1}"
            scratch.mkdir()
            env.update(TMP=str(scratch), TEMP=str(scratch))
            start = perf_counter_ns()
            process = subprocess.run([sys.executable, "-B", script, "--worker", str(corpus), str(scratch)],
                                     cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                                     errors="replace", timeout=180, creationflags=subprocess.CREATE_NO_WINDOW)
            if process.returncode:
                raise RuntimeError(f"Run {index + 1} exited {process.returncode}:\n{process.stderr}")
            row = json.loads(process.stdout)
            row["startup_ms"] = (row.pop("first_event_ns") - start) / 1e6
            runs.append(row)
            print(f"Completed run {index + 1}/{repeats}", file=sys.stderr, flush=True)

    summary = {}
    for key, value in runs[0].items():
        samples = [item for row in runs for item in row[key]] if isinstance(value, list) else [
            row[key] for row in runs
        ]
        summary[key] = {"median": median(samples), "min": min(samples), "max": max(samples)}
    return {
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "processor": os.environ.get("PROCESSOR_IDENTIFIER"),
        "logical_cpus": os.cpu_count(),
        "python": platform.python_version(),
        "packages": {name: version(name) for name in ("PySide6-Essentials", "shiboken6", "Pillow", "pillow-heif")},
        "git_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "corpus": {"sha256": digest, "jpeg_count": IMAGE_COUNT, "12mp_count": PREVIEW_COUNT},
        "runs": runs,
        "summary": summary,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--output", type=Path, help="Write all measurements and the summary as JSON.")
    parser.add_argument("--worker", nargs=2, type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("The process memory measurements require Windows.")
    if args.worker:
        if not os.environ.get("QT_QPA_PLATFORM", "").startswith("offscreen:"):
            parser.error("The benchmark worker requires Qt offscreen.")
        return run_worker(*args.worker)
    if args.runs < 1:
        parser.error("--runs must be positive.")
    report = json.dumps(measure(args.runs), indent=2) + "\n"
    if args.output:
        args.output.write_text(report, encoding="utf-8")
    else:
        print(report, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
