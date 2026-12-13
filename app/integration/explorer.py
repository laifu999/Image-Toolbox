"""Owned per-user static Explorer verbs. Nothing is registered at startup."""

import ctypes
from pathlib import Path

from app.core.codecs import input_suffixes
from app.utils.paths import PROJECT_ROOT

OWNER = "ImageToolbox.Phase3"
BASE = r"Software\Classes\SystemFileAssociations"
VERBS = (
    ("01PNG", "轉換成 PNG", "--quick PNG"),
    ("02JPG", "轉換成 JPG", "--quick JPG"),
    ("03WebP", "轉換成 WebP", "--quick WebP"),
    ("04Compress", "壓縮圖片", "--page compress"),
    ("05Resize", "調整尺寸", "--page resize"),
    ("06Info", "查看圖片資訊", "--page info"),
    ("07Open", "使用 Image Toolbox 開啟", "--page convert"),
)


class RegistryConflict(OSError):
    pass


class UserRegistry:
    def __init__(self):
        import winreg

        self.api = winreg
        self.root = winreg.HKEY_CURRENT_USER

    def read(self, path):
        try:
            key = self.api.OpenKey(self.root, path)
        except FileNotFoundError:
            return None
        with key:
            subkeys, count, _ = self.api.QueryInfoKey(key)
            values = {}
            for index in range(count):
                name, value, kind = self.api.EnumValue(key, index)
                values[name] = value if kind == self.api.REG_SZ else (value, kind)
            return values, [self.api.EnumKey(key, i) for i in range(subkeys)]

    def write(self, path, values):
        with self.api.CreateKeyEx(self.root, path, 0, self.api.KEY_SET_VALUE) as key:
            for name, value in values.items():
                self.api.SetValueEx(key, name, 0, self.api.REG_SZ, value)

    def delete(self, path):
        try:
            self.api.DeleteKey(self.root, path)
        except FileNotFoundError:
            pass

    def delete_values(self, path, names):
        with self.api.OpenKey(self.root, path, 0, self.api.KEY_SET_VALUE) as key:
            for name in names:
                self.api.DeleteValue(key, name)


def notify_explorer():
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)


def menu_tree(project, formats):
    project = Path(project)
    python = project / ".venv" / "Scripts" / "pythonw.exe"
    main = project / "main.py"
    icon = project / "assets" / "icons" / "icon.ico"
    command_base = f'"{python}" "{main}" --shell-single'
    roots = {}
    for extension in sorted(formats):
        root = BASE + fr"\{extension}\shell\{OWNER}"
        cascade = root + r"\ExtendedSubCommandsKey"
        shell = cascade + r"\shell"
        tree = {
            root: {"ImageToolboxOwner": OWNER, "MUIVerb": "Image Toolbox（單張）",
                   "Icon": f'"{icon}",0', "MultiSelectModel": "Single"},
            cascade: {},
            shell: {},
        }
        for key, title, args in VERBS:
            verb = shell + "\\" + key
            tree[verb] = {"MUIVerb": title, "MultiSelectModel": "Single"}
            tree[verb + r"\command"] = {"": f'{command_base} {args} -- "%1"'}
        roots[root] = tree
    return roots


class ExplorerIntegration:
    def __init__(self, registry=None, project=PROJECT_ROOT, publish=None):
        self.registry = registry if registry is not None else UserRegistry()
        self.project = Path(project)
        self.roots = menu_tree(project, input_suffixes())
        # Check all known extensions so a removed codec does not leave an old menu.
        from app.core.codecs import FORMATS, READ_ONLY

        all_suffixes = {suffix for info in FORMATS for suffix in info.suffixes}
        all_suffixes.update(suffix for suffixes in READ_ONLY.values() for suffix in suffixes)
        self.allowed = menu_tree(project, all_suffixes)
        self.publish = publish if publish is not None else notify_explorer

    def snapshots(self):
        found = {}
        for root, tree in self.allowed.items():
            current = self.registry.read(root)
            if current is None:
                continue
            if current[0].get("ImageToolboxOwner") != OWNER:
                raise RegistryConflict("發現同名但不屬於 Image Toolbox 的項目，已保留登錄設定。")
            snapshot = found[root] = {}
            for path, expected in tree.items():
                node = self.registry.read(path)
                if node is None:
                    continue
                values, children = node
                if any(name not in expected or not isinstance(value, str) for name, value in values.items()) or any(
                    path + "\\" + child not in tree for child in children
                ):
                    raise RegistryConflict("右鍵選單內含自訂項目，已保留登錄設定。")
                snapshot[path] = values
        return found

    def status(self):
        found = self.snapshots()
        if not found:
            return "off"
        return "enabled" if found == self.roots else "partial"

    def set_enabled(self, enabled):
        if enabled and not all((self.project / relative).is_file() for relative in (
            ".venv/Scripts/pythonw.exe", "main.py", "assets/icons/icon.ico",
        )):
            raise OSError("缺少專案啟動程式、虛擬環境或圖示，無法註冊右鍵選單。")
        before = self.snapshots()
        target = self.roots if enabled else {}
        try:
            self.apply(before, target)
        except OSError:
            # Only restore this app's known, owned keys.
            self.apply(self.snapshots(), before)
            raise
        self.publish()

    def apply(self, before, target):
        for root in before.keys() - target.keys():
            for path in reversed(tuple(before[root])):
                self.registry.delete(path)
        for root, tree in target.items():
            old = before.get(root, {})
            # Install and repair fill only known entries. A rollback restores partial snapshots too.
            for path in reversed(tuple(old)):
                if path not in tree:
                    self.registry.delete(path)
                else:
                    obsolete = old[path].keys() - tree[path].keys()
                    if obsolete:
                        self.registry.delete_values(path, obsolete)
            for path, values in tree.items():
                if old.get(path) != values or path not in old:
                    self.registry.write(path, values)
