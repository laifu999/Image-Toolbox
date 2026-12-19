import json
from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths

from app.config.metrics import ZOOM_LEVELS
from app.core.codecs import output_formats

VERSION = "v1.2.0"
OUTPUT_FORMATS = output_formats()
TOOL_KEYS = frozenset({"convert", "compress", "resize", "rename", "info", "transparency"})
DEFAULTS = {
    "theme": "system",
    "zoom": 100,
    "output": "",
    "format": "PNG",
    "quality": 90,
    "remember": True,
    "collapsed": False,
    "presets": {},
    "pages": {},
    "animation": {},
    "geometry": "",
    "splitters": {},
}


class Settings:
    def __init__(self, path=None):
        if path is None:
            location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
            path = Path(location) / "settings.ini"
        self.store = QSettings(str(path), QSettings.Format.IniFormat)
        try:
            data = json.loads(self.store.value("application", "{}", type=str))
        except (ValueError, TypeError):
            data = {}
        self.data = deepcopy(DEFAULTS)
        if isinstance(data, dict):
            for key, default in DEFAULTS.items():
                value = data.get(key)
                if type(value) is type(default):
                    self.data[key] = value
        if self.data["format"] not in OUTPUT_FORMATS:
            self.data["format"] = DEFAULTS["format"]
        if not 1 <= self.data["quality"] <= 100:
            self.data["quality"] = DEFAULTS["quality"]
        if self.data["zoom"] not in ZOOM_LEVELS:
            self.data["zoom"] = DEFAULTS["zoom"]
        self.data["pages"] = {
            key: {"parameters": state.get("parameters", {})}
            for key, state in self.data["pages"].items() if key in TOOL_KEYS and isinstance(state, dict)
        }
        self.data["splitters"] = {key: value for key, value in self.data["splitters"].items() if key in TOOL_KEYS}
        self.data["presets"] = {
            name: {key: values for key, values in preset.items() if key in TOOL_KEYS}
            for name, preset in self.data["presets"].items() if isinstance(preset, dict)
        }
        self.data["presets"] = {name: preset for name, preset in self.data["presets"].items() if preset}

    def save(self):
        self.store.setValue("application", json.dumps(self.data, ensure_ascii=False))
        self.store.sync()
        return self.store.status() == QSettings.Status.NoError

    def reset(self):
        self.data = deepcopy(DEFAULTS)
        return self.save()
