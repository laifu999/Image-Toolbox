from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSplitter, QSplitterHandle,
    QToolButton, QVBoxLayout,
)

from app.widgets.icons import icon
from app.config.metrics import GAP, ICON, PADDING, metric


def label(text, role="", wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(wrap)
    if role:
        widget.setObjectName(role)
    return widget


def button(text, image=None, primary=False):
    widget = QPushButton(text)
    if image:
        widget.setIcon(icon(image))
        metric(widget, "setIconSize", ICON, ICON)
    if primary:
        widget.setObjectName("primary")
    return widget


def tool_button(name, description, color="#7189af"):
    widget = QToolButton()
    widget.setObjectName("square")
    widget.setIcon(icon(name, color))
    metric(widget, "setIconSize", ICON, ICON)
    widget.setToolTip(description)
    widget.setAccessibleName(description)
    widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    return widget


class IconLabel(QLabel):
    def __init__(self, glyph, size=ICON):
        super().__init__()
        self.glyph = icon(glyph)
        metric(self, "setFixedSize", size, size)

    def paintEvent(self, event):
        from PySide6.QtGui import QPainter

        painter = QPainter(self)
        self.glyph.paint(painter, self.rect())


def card(title=None, *, margin=PADDING):
    widget = QFrame()
    widget.setObjectName("card")
    layout = QVBoxLayout(widget)
    metric(layout, "setContentsMargins", margin, margin, margin, margin)
    metric(layout, "setSpacing", GAP)
    if title:
        layout.addWidget(label(title, "heading"))
    return widget, layout


def scroll_area(content, parent=None):
    area = QScrollArea(parent)
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(content)
    return area


def line(role="separator"):
    rule = QFrame()
    rule.setObjectName(role)
    rule.setFixedHeight(1)
    return rule


class WorkspaceSplitter(QSplitter):
    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)
        self.setChildrenCollapsible(False)
        metric(self, "setHandleWidth", 12)

    def createHandle(self):
        return SplitterGrip(self.orientation(), self)


class SplitterGrip(QSplitterHandle):
    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        grip = QFrame()
        grip.setObjectName("grip")
        metric(grip, "setFixedSize", *((3, 32) if orientation == Qt.Orientation.Horizontal else (32, 3)))
        grip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(grip, 0, Qt.AlignmentFlag.AlignCenter)
        self.setToolTip("拖曳調整區域大小")
