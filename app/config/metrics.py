from PySide6.QtCore import QObject, QSize
from PySide6.QtWidgets import QApplication

ZOOM_LEVELS = (85, 100, 110, 125, 150)
BODY_PT = 11
ICON = 22
CONTROL = 38
PADDING = 16
GAP = 12
SMALL_GAP = 8
SIDEBAR = 236
NAV_HEIGHT = 44


def scaled(value, percent=None):
    if percent is None:
        percent = QApplication.instance().property("interfaceZoom") or 100
    return max(1, round(value * percent / 100)) if value else 0


def metric(obj, method, *base):
    """Keep base dimensions in logical pixels for live zoom changes."""
    if not hasattr(obj, "_ui_metrics"):
        obj._ui_metrics = {}
    obj._ui_metrics[method] = base
    _apply(obj, method, base)


def _apply(obj, method, base):
    values = [scaled(value) for value in base]
    setter = getattr(obj, method)
    if method == "setIconSize":
        setter(QSize(*values))
    else:
        setter(*values)


def refresh_metrics(root):
    for obj in (root, *root.findChildren(QObject)):
        for method, base in getattr(obj, "_ui_metrics", {}).items():
            _apply(obj, method, base)
