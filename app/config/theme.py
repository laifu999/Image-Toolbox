import re

from PySide6.QtGui import QColor, QPalette

from app.config.metrics import BODY_PT, scaled

from app.utils.paths import ASSETS

LIGHT = {
    "window": "#f0f4fa", "card": "#ffffff", "soft": "#f6f8fc", "line": "#d9e2ef",
    "text": "#15243d", "muted": "#435773", "accent": "#184896", "primary": "#174790",
    "hover": "#eaf1fc", "press": "#dbe8fa", "selected": "#e0ecff",
    "disabled": "#64768f", "disabled_bg": "#e9eff7", "drop": "#f0f5ff",
    "dash": "#95add1", "scroll": "#adbed5", "handle": "#b8c9df",
}
DARK = {
    "window": "#101827", "card": "#172336", "soft": "#111d2f", "line": "#2c3c55",
    "text": "#e6eefb", "muted": "#b9cae3", "accent": "#a5c7ff", "primary": "#2157a6",
    "hover": "#243957", "press": "#29476c", "selected": "#25446d",
    "disabled": "#8d9db8", "disabled_bg": "#222f43", "drop": "#152842",
    "dash": "#496a94", "scroll": "#455c7d", "handle": "#475e80",
}


def apply_theme(app, dark, zoom):
    app.setProperty("interfaceZoom", zoom)
    font = app.font()
    font.setPointSizeF(BODY_PT * zoom / 100)
    app.setFont(font)
    colors = DARK if dark else LIGHT
    palette = QPalette()
    for role, name in {
        "Window": "window", "WindowText": "text", "Base": "card", "Text": "text",
        "Button": "soft", "ButtonText": "text", "AlternateBase": "soft",
        "ToolTipBase": "card", "ToolTipText": "text", "PlaceholderText": "muted",
        "Highlight": "selected", "HighlightedText": "text", "Link": "accent",
    }.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(colors[name]))
    for role in ("Text", "WindowText", "ButtonText"):
        palette.setColor(QPalette.ColorGroup.Disabled, getattr(QPalette.ColorRole, role), QColor(colors["disabled"]))
    app.setPalette(palette)
    stylesheet = (ASSETS / "styles" / "application.qss").read_text(encoding="utf-8")
    for name, value in colors.items():
        stylesheet = stylesheet.replace(f"@{name}@", value)
    stylesheet = stylesheet.replace("@icons@", (ASSETS / "icons").as_posix())
    stylesheet = re.sub(r"\b(\d+)(pt|px)\b", lambda match: (
        f"{int(match[1]) * zoom / 100:g}pt" if match[2] == "pt" else f"{scaled(int(match[1]), zoom)}px"
    ), stylesheet)
    app.setStyleSheet(stylesheet)
