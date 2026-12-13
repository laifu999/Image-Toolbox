from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QLabel, QPushButton, QScrollArea, QSplitter, QSplitterHandle,
    QToolButton, QVBoxLayout,
)

from app.widgets.icons import icon, set_icon
from app.config.metrics import GAP, ICON, PADDING, SMALL_GAP, metric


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
        set_icon(widget, image)
        metric(widget, "setIconSize", ICON, ICON)
    if primary:
        widget.setObjectName("primary")
    return widget


def tool_button(name, description):
    widget = QToolButton()
    widget.setObjectName("square")
    set_icon(widget, name)
    metric(widget, "setIconSize", ICON, ICON)
    widget.setToolTip(description)
    widget.setAccessibleName(description)
    widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    return widget


class IconLabel(QLabel):
    def __init__(self, glyph, size=ICON):
        super().__init__()
        self.glyph = glyph
        metric(self, "setFixedSize", size, size)

    def paintEvent(self, event):
        painter = QPainter(self)
        icon(self.glyph, "subtle_glyph").paint(painter, self.rect())


def section(title=None, *, margin=PADDING, role=""):
    widget = QFrame()
    if role:
        widget.setObjectName(role)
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
        metric(self, "setHandleWidth", SMALL_GAP)

    def createHandle(self):
        return SplitterGrip(self.orientation(), self)


class SplitterGrip(QSplitterHandle):
    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        grip = QFrame()
        grip.setObjectName("grip")
        if orientation == Qt.Orientation.Horizontal:
            grip.setFixedWidth(1)
            alignment = Qt.AlignmentFlag.AlignHCenter
        else:
            grip.setFixedHeight(1)
            alignment = Qt.AlignmentFlag.AlignVCenter
        grip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(grip, 0, 0, alignment)
        self.setToolTip("拖曳調整區域大小")
