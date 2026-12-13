from PySide6.QtCore import QObject, QSize
from PySide6.QtWidgets import QApplication

ZOOM_LEVELS = (85, 100, 110, 125, 150)
BODY_PT = 10
TITLE_PT = 16
HEADING_PT = 11
CAPTION_PT = 9
ICON = 16
CONTROL = 32
CONTROL_RADIUS = 6
PADDING = 12
GAP = 10
SMALL_GAP = 8
TIGHT_GAP = 4
SIDEBAR = 196
SIDEBAR_COMPACT = 52
SIDEBAR_THRESHOLD = 1010
NAV_HEIGHT = 32
TABLE_ROW = 32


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
