import json
import os
from shutil import copyfile
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

from app.integration.launch import parse_launch
from app.ui.quick_conversion import quick_options
from app.utils.paths import PROJECT_ROOT


class MemoryRegistry:
    def __init__(self):
        self.nodes = {}

    def read(self, path):
        if path not in self.nodes:
            return None
        prefix = path + "\\"
        children = [node[len(prefix):] for node in self.nodes if node.startswith(prefix) and "\\" not in node[len(prefix):]]
        return self.nodes[path].copy(), children

    def write(self, path, values):
        self.nodes.setdefault(path, {}).update(values)

    def delete(self, path):
        if any(node.startswith(path + "\\") for node in self.nodes):
            raise OSError("not empty")
        self.nodes.pop(path, None)

    def delete_values(self, path, names):
        for name in names:
            del self.nodes[path][name]


NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PIPE_PEER = '''
from dataclasses import asdict
import json, sys
from pathlib import Path
from PySide6.QtCore import QCoreApplication
from app.integration.instance import SingleInstance
from app.integration.launch import LaunchRequest

app = QCoreApplication([])
root, token = Path(sys.argv[1]), sys.argv[2]
request = LaunchRequest("resize", "", (sys.argv[3], sys.argv[4]))
service = SingleInstance(root, "phase3-test")

def accepted(item):
    with (root / "messages.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(asdict(item), ensure_ascii=False) + "\\n")

service.received.connect(accepted)
owner = service.start_or_forward(request, timeout=8)
if owner:
    accepted(request)
(root / token).write_text("owner" if owner else "forwarded", encoding="utf-8")
if owner:
    app.exec()
'''


class IntegrationTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows Explorer integration")
    def test_registry_install_repair_status_and_remove_only_owned_entries(self):
        from app.integration.explorer import BASE, OWNER, ExplorerIntegration, RegistryConflict

        registry = MemoryRegistry()
        unrelated = BASE + r"\.png\shell\OtherTool"
        registry.write(unrelated, {"": "unchanged"})
        notices = []
        menu = ExplorerIntegration(registry, project=PROJECT_ROOT, publish=lambda: notices.append(1))
        self.assertEqual(menu.status(), "off")
        menu.set_enabled(True)
        first = menu.snapshots()
        self.assertEqual(menu.status(), "enabled")
        self.assertIn(BASE + rf"\.heic\shell\{OWNER}", first)
        menu.set_enabled(True)
        self.assertEqual(menu.snapshots(), first)
        png = BASE + rf"\.png\shell\{OWNER}"
        command = png + r"\ExtendedSubCommandsKey\shell\01PNG\command"
        self.assertIn('--shell-single --quick PNG -- "%1"', registry.nodes[command][""])
        self.assertEqual(registry.nodes[png]["MultiSelectModel"], "Single")
        registry.nodes[command][""] = "missing old path"
        self.assertEqual(menu.status(), "partial")
        menu.set_enabled(True)
        self.assertEqual(menu.snapshots(), first)
        registry.write(png + r"\Foreign", {"": "external"})
        with self.assertRaises(RegistryConflict):
            menu.set_enabled(False)
        registry.delete(png + r"\Foreign")
        menu.set_enabled(False)
        self.assertEqual(registry.nodes, {unrelated: {"": "unchanged"}})
        self.assertEqual(len(notices), 4)

    def test_launch_multi_import_and_quick_options(self):
        paths = ("相片 空格 & %TEMP%.png", "另一張 (1).webp")
        request = parse_launch(["--page", "info", "--", *paths])
        self.assertEqual(request.page, "info")
        self.assertEqual(tuple(Path(path).name for path in request.paths), paths)
        with self.assertRaisesRegex(ValueError, "一次只接受"):
            parse_launch(["--shell-single", "--page", "info", "--", *paths])
        shell = parse_launch(["--shell-single", "--quick", "JPG", "--", paths[0]])
        self.assertEqual(shell.quick, "JPG")
        options = quick_options(shell.quick, {"quality": 67, "output": "ignore-destination"})
        self.assertEqual((options.format, options.quality, options.resize, options.folder), ("JPG", 67, None, None))

    def test_concurrent_pipe_forwarding_and_restart_after_termination(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = temporary.name
        if directory:
            root = Path(directory)
            processes = []
            self.addCleanup(lambda: [stop_process(process) for process in processes])

            def peer(token):
                args = [str(root / f"{token} 相片 & %TEMP%.png"), str(root / f"{token} 空白圖.jpg")]
                # The Windows venv launcher would leave its Python child alive after kill().
                env = os.environ.copy()
                python = sys.executable
                if sys.platform == "win32":
                    python = sys._base_executable
                    env["PYTHONPATH"] = str(Path(sys.prefix) / "Lib" / "site-packages")
                process = subprocess.Popen(
                    [python, "-c", PIPE_PEER, str(root), token, *args],
                    cwd=PROJECT_ROOT, creationflags=NO_WINDOW,
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env,
                )
                processes.append(process)
                return process, args

            first, first_paths = peer("first")
            second, second_paths = peer("second")
            self.wait_files(root / "first", root / "second")
            a, b = [(root / token).read_text(encoding="utf-8") for token in ("first", "second")]
            self.assertCountEqual((a, b), ("owner", "forwarded"))
            owner = first if a == "owner" else second
            peer_process = second if a == "owner" else first
            self.assertEqual(peer_process.wait(timeout=5), 0)
            messages = [json.loads(line) for line in (root / "messages.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertCountEqual([item["paths"] for item in messages], [first_paths, second_paths])
            self.assertTrue(all(item["page"] == "resize" for item in messages))
            owner.kill()
            owner.wait(timeout=5)
            restarted, _ = peer("restarted")
            self.wait_files(root / "restarted")
            self.assertEqual((root / "restarted").read_text(encoding="utf-8"), "owner")
            stop_process(restarted)
            for process in processes:
                stop_process(process)

    def wait_files(self, *files):
        end = monotonic() + 12
        while not all(file.exists() for file in files) and monotonic() < end:
            sleep(0.025)
        self.assertTrue(all(file.exists() for file in files), files)

    @unittest.skipUnless(sys.platform == "win32", "Windows shortcuts")
    def test_shortcut_target_icon_and_working_directory(self):
        with TemporaryDirectory(prefix="Image Toolbox 桌面 ") as folder, TemporaryDirectory() as probe:
            script = PROJECT_ROOT / "scripts" / "create_shortcut.ps1"
            created = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                      "-File", str(script), "-DesktopDirectory", folder],
                                     capture_output=True, timeout=20, creationflags=NO_WINDOW)
            self.assertEqual(created.returncode, 0, created.stderr.decode(errors="replace"))
            link = Path(folder) / "Image Toolbox.lnk"
            self.assertTrue(link.is_file())
            observed = Path(probe) / link.name
            copyfile(link, observed)
            escaped = str(observed).replace("'", "''")
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{escaped}'); "
                 "$s.TargetPath; $s.Arguments; $s.WorkingDirectory; $s.IconLocation"],
                check=True, capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW,
            ).stdout.splitlines()
            self.assertEqual(Path(result[0]), PROJECT_ROOT / ".venv" / "Scripts" / "pythonw.exe")
            self.assertEqual(result[1], f'"{PROJECT_ROOT / "main.py"}"')
            self.assertEqual(Path(result[2]), PROJECT_ROOT)
            self.assertEqual(result[3], str(PROJECT_ROOT / "assets" / "icons" / "icon.ico") + ",0")


def stop_process(process):
    if process.poll() is None:
        process.kill()
        process.wait(timeout=5)
    if process.stderr:
        process.stderr.close()
