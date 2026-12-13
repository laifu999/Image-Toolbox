from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from app.widgets.common import label, line
from app.config.metrics import SMALL_GAP, TIGHT_GAP, metric


def combo(values, current=None):
    field = QComboBox()
    field.addItems(values)
    if current is not None:
        field.setCurrentText(current)
    field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    field.setMinimumContentsLength(1)
    field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    return field


def spin(value, low, high, suffix=""):
    field = QSpinBox()
    field.setRange(low, high)
    field.setValue(value)
    field.setSuffix(suffix)
    field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    metric(field, "setMinimumWidth", 55)
    return field


class CheckboxCaption(QLabel):
    def __init__(self, title, control):
        super().__init__(title)
        self.control = control
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setBuddy(control)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.control.click()
            event.accept()
        else:
            super().mouseReleaseEvent(event)


class Parameters(QWidget):
    changed = Signal()

    def __init__(self, *, inline_labels=False):
        super().__init__()
        self.inline_labels = inline_labels
        self.fields = {}
        self.rows = {}
        self.captions = {}
        self.restoring = False
        self.form = QVBoxLayout(self)
        metric(self.form, "setContentsMargins", 0, 0, TIGHT_GAP, TIGHT_GAP)
        metric(self.form, "setSpacing", SMALL_GAP)
        self.form.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)

    def section(self, title):
        if self.form.count():
            self.form.addWidget(line())
        self.form.addWidget(label(title, "subheading"))

    def field(self, field, name, title):
        self.form.addWidget(self.field_row(field, name, title))
        return field

    def field_row(self, field, name, title):
        row = QWidget()
        layout = QHBoxLayout(row) if self.inline_labels else QVBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        metric(layout, "setSpacing", TIGHT_GAP)
        caption = label(title, "muted", True)
        caption.setBuddy(field)
        self.captions[name] = caption
        stretch = 1 if self.inline_labels else 0
        layout.addWidget(caption, stretch)
        layout.addWidget(self.bind(field, name, title), stretch)
        self.rows[name] = row
        return row

    def choice(self, name, title, values, current=None):
        return self.field(combo(values, current), name, title)

    def number(self, name, title, value, low, high, suffix=""):
        return self.field(spin(value, low, high, suffix), name, title)

    def text(self, name, title, value="", placeholder=""):
        field = QLineEdit(value)
        field.setPlaceholderText(placeholder)
        return self.field(field, name, title)

    def check(self, name, title, checked=False):
        field = QCheckBox()
        field.setProperty("indicatorOnly", True)
        field.setChecked(checked)
        self.bind(field, name, title)
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        metric(layout, "setSpacing", SMALL_GAP)
        layout.addWidget(field, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(CheckboxCaption(title, field), 1)
        self.form.addWidget(row)
        self.rows[name] = row
        return field

    def pair(self, fields):
        group = QWidget()
        row = QHBoxLayout(group)
        row.setContentsMargins(0, 0, 0, 0)
        metric(row, "setSpacing", SMALL_GAP)
        for name, title, field in fields:
            row.addWidget(self.field_row(field, name, title), 1)
        self.form.addWidget(group)
        return group

    def show_fields(self, visible, *fields):
        for field in fields:
            self.rows.get(field.objectName(), field).setVisible(visible)

    def rename_field(self, name, title):
        self.captions[name].setText(title)
        self.fields[name].setAccessibleName(title)

    def bind(self, field, name, title):
        self.fields[name] = field
        field.setObjectName(name)
        field.setAccessibleName(title)
        if isinstance(field, QComboBox):
            signal = field.currentTextChanged
        elif isinstance(field, QCheckBox):
            signal = field.toggled
        elif isinstance(field, QLineEdit):
            signal = field.textChanged
        else:
            signal = field.valueChanged
        signal.connect(self.notify)
        return field

    def notify(self, *_):
        if not self.restoring:
            self.update_controls()
            self.changed.emit()

    def update_controls(self):
        """Update enabled states and derived values."""

    def values(self):
        values = {}
        for key, field in self.fields.items():
            if isinstance(field, QComboBox):
                values[key] = field.currentText()
            elif isinstance(field, QCheckBox):
                values[key] = field.isChecked()
            elif isinstance(field, QLineEdit):
                values[key] = field.text()
            else:
                values[key] = field.value()
        return values

    def set_values(self, values):
        if not isinstance(values, dict):
            return
        self.restoring = True
        for key, value in values.items():
            field = self.fields.get(key)
            if isinstance(field, QComboBox) and isinstance(value, str) and field.findText(value) >= 0:
                field.setCurrentText(value)
            elif isinstance(field, QCheckBox) and isinstance(value, bool):
                field.setChecked(value)
            elif isinstance(field, QLineEdit) and isinstance(value, str):
                field.setText(value)
            elif isinstance(field, QSpinBox) and type(value) is int:
                field.setValue(max(field.minimum(), min(field.maximum(), value)))
        self.restoring = False
        self.notify()

    def finish(self):
        self.form.addStretch()
        self.update_controls()


def set_spin(field, value):
    with QSignalBlocker(field):
        field.setValue(value)
