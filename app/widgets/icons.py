from functools import lru_cache

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QWidget

from app.config.theme import colors_for

PATHS = {
    "eraser": '<path d="m3 13 10-10a2 2 0 0 1 3 0l5 5a2 2 0 0 1 0 3L11 21H8l-5-5a2 2 0 0 1 0-3ZM7 9l8 8m-4 4h10"/>',
    "pipette": '<path d="m14 6 3-3a3 3 0 0 1 4 4l-3 3m-6-6 8 8M13 7 4 16l-1 5 5-1 9-9"/>',
    "document": '<path d="M5 3h9l5 5v13H5zM14 3v5h5M9 12h6m-6 4h6"/>',
    "previous": '<path d="m15 6-6 6 6 6"/>',
    "next": '<path d="m9 6 6 6-6 6"/>',
    "convert": '<path d="M3 7h17m-4-4 4 4-4 4M21 17H4m4 4-4-4 4-4"/>',
    "compress": '<path d="M3 8h5V3m13 5h-5V3M3 16h5v5m13-5h-5v5M9 12h6"/>',
    "resize": '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="m10 14 6-6m-5 0h5v5M3 16h5v5"/>',
    "rename": '<path d="M4 7h16M4 17h16M8 3 6 21M17 3l-2 18"/>',
    "film": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16m10-16v16M3 9h4m-4 6h4m10-6h4m-4 6h4"/>',
    "play": '<path d="M8 5v14l11-7z"/>',
    "pause": '<path d="M8 5v14m8-14v14"/>',
    "step_back": '<path d="M7 5v14m10-13-8 6 8 6z"/>',
    "step_next": '<path d="M17 5v14M7 6l8 6-8 6z"/>',
    "fullscreen": '<path d="M10 4H4v6m10-6h6v6M4 14v6h6m10-6v6h-6"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/>',
    "settings": '<path d="m10 3-.6 2.4-2 .9-2.1-.9-2 3.5L5 10.5v3l-1.7 1.6 2 3.5 2.1-.9 2 .9.6 2.4h4l.6-2.4 2-.9 2.1.9 2-3.5-1.7-1.6v-3l1.7-1.6-2-3.5-2.1.9-2-.9L14 3z"/><circle cx="12" cy="12" r="3"/>',
    "sidebar": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>',
    "moon": '<path d="M20.5 14A8.5 8.5 0 0 1 10 3.5 8.7 8.7 0 1 0 20.5 14z"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "folder": '<path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "remove": '<path d="M6 12h12"/><circle cx="12" cy="12" r="9"/>',
    "trash": '<path d="M3 6h18M9 6V3h6v3M6 6l1 14h10l1-14M10 10v6m4-6v6"/>',
    "upload": '<path d="M12 15V3m-5 5 5-5 5 5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="15.5" cy="8.5" r="1.5"/><path d="m3 16 5-5 5 5 3-3 5 5"/>',
    "clipboard": '<rect x="8" y="3" width="8" height="4" rx="1"/><path d="M8 5H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2M8 13h8m-8 4h5"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
}


def icon(name, role="glyph"):
    colors = colors_for(QApplication.instance())
    return _icon(name, colors[role], colors["disabled"])


def set_icon(widget, name, role="glyph"):
    widget._ui_icon = (name, role)
    widget.setIcon(icon(name, role) if name else QIcon())


def refresh_icons(root):
    for widget in root.findChildren(QWidget):
        spec = getattr(widget, "_ui_icon", None)
        if spec and spec[0]:
            widget.setIcon(icon(*spec))


def _add_pixmaps(result, name, color, mode):
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        f'{PATHS[name]}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("ascii")))
    for scale in (1, 2, 3):
        pixmap = QPixmap(32 * scale, 32 * scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        pixmap.setDevicePixelRatio(scale)
        result.addPixmap(pixmap, mode)


@lru_cache(maxsize=96)
def _icon(name, color, disabled):
    result = QIcon()
    _add_pixmaps(result, name, color, QIcon.Mode.Normal)
    _add_pixmaps(result, name, disabled, QIcon.Mode.Disabled)
    return result
