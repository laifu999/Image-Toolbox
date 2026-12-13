import re

from PySide6.QtGui import QColor, QPalette

from app.config.metrics import CAPTION_PT, CONTROL, CONTROL_RADIUS, HEADING_PT, TITLE_PT, BODY_PT, scaled

from app.utils.paths import ASSETS

LIGHT = {
    "window": "#ffffff", "chrome": "#f7f7f8", "sidebar": "#ededf0", "canvas": "#f5f5f7",
    "field": "#ffffff", "alternate": "#f7f7f8", "line": "#dedee2", "control_line": "#cdced4",
    "text": "#212124", "muted": "#5e6069", "glyph": "#52545e", "subtle_glyph": "#747680",
    "accent": "#005ecf", "primary": "#0063d8", "primary_hover": "#0058c4", "primary_press": "#0049a7",
    "on_primary": "#ffffff", "hover": "#e8e8ec", "press": "#dadbe1", "selected": "#deebff",
    "disabled": "#82848d", "disabled_bg": "#efeff2", "scroll": "#adadb6", "drop_line": "#9b9da7",
    "checker_light": "#fafafb", "checker_dark": "#e7e7eb",
}
DARK = {
    "window": "#232325", "chrome": "#29292c", "sidebar": "#2d2d31", "canvas": "#1d1d20",
    "field": "#303034", "alternate": "#28282b", "line": "#3d3d43", "control_line": "#515158",
    "text": "#f0f0f2", "muted": "#b0b0b9", "glyph": "#c8c8cf", "subtle_glyph": "#92939e",
    "accent": "#85b7ff", "primary": "#0866d7", "primary_hover": "#0961c9", "primary_press": "#0754b5",
    "on_primary": "#ffffff", "hover": "#38383e", "press": "#46464d", "selected": "#293f5c",
    "disabled": "#868690", "disabled_bg": "#323238", "scroll": "#65656f", "drop_line": "#757580",
    "checker_light": "#34343a", "checker_dark": "#26262b",
}


def colors_for(app):
    return DARK if app.property("darkInterface") else LIGHT


def apply_theme(app, dark, zoom):
    app.setProperty("interfaceZoom", zoom)
    app.setProperty("darkInterface", dark)
    font = app.font()
    font.setPointSizeF(BODY_PT * zoom / 100)
    app.setFont(font)
    colors = colors_for(app)
    palette = QPalette()
    for role, name in {
        "Window": "window", "WindowText": "text", "Base": "field", "Text": "text",
        "Button": "field", "ButtonText": "text", "AlternateBase": "alternate",
        "ToolTipBase": "field", "ToolTipText": "text", "PlaceholderText": "muted",
        "Highlight": "selected", "HighlightedText": "text", "Link": "accent", "Accent": "accent",
        "Light": "checker_light", "Midlight": "hover", "Mid": "control_line",
        "Dark": "checker_dark", "Shadow": "line",
    }.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(colors[name]))
    for role in ("Text", "WindowText", "ButtonText", "PlaceholderText"):
        palette.setColor(QPalette.ColorGroup.Disabled, getattr(QPalette.ColorRole, role), QColor(colors["disabled"]))
    app.setPalette(palette)
    stylesheet = (ASSETS / "styles" / "application.qss").read_text(encoding="utf-8")
    tokens = colors | {
        "title": f"{TITLE_PT}pt", "heading": f"{HEADING_PT}pt", "caption": f"{CAPTION_PT}pt",
        "control": f"{CONTROL - 2}px", "radius": f"{CONTROL_RADIUS}px",
        "icons": (ASSETS / "icons").as_posix(),
    }
    stylesheet = re.sub(r"@(\w+)@", lambda match: tokens[match[1]], stylesheet)
    stylesheet = re.sub(r"\b(\d+)(pt|px)\b", lambda match: (
        f"{int(match[1]) * zoom / 100:g}pt" if match[2] == "pt" else f"{scaled(int(match[1]), zoom)}px"
    ), stylesheet)
    app.setStyleSheet(stylesheet)
