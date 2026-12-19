from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from app.ui.pages.compress import CompressParameters
from app.ui.pages.convert import ConvertParameters
from app.ui.pages.information import InformationParameters
from app.ui.pages.rename import RenameParameters
from app.ui.pages.resize import ResizeParameters
from app.widgets.common import WorkspaceSplitter, scroll_area, section
from app.widgets.file_list import FileList
from app.widgets.output import OutputPanel
from app.widgets.preview import Preview
from app.config.metrics import metric
from app.core.codecs import input_suffixes


@dataclass(frozen=True)
class Tool:
    key: str
    title: str
    description: str
    icon: str
    parameters: type


TOOLS = (
    Tool("convert", "圖片格式轉換", "設定輸出格式、畫質與圖片資訊的保留方式。", "convert", ConvertParameters),
    Tool("compress", "圖片壓縮", "依畫質或目標檔案大小設定壓縮選項。", "compress", CompressParameters),
    Tool("resize", "尺寸調整", "依尺寸、百分比或最長邊設定圖片大小。", "resize", ResizeParameters),
    Tool("rename", "批次重新命名", "設定檔名規則，檢視原始名稱與預覽名稱。", "rename", RenameParameters),
    Tool("info", "圖片資訊", "檢視檔案屬性、色彩資訊與內嵌的中繼資料。", "info", InformationParameters),
)


class ToolPage(QWidget):
    changed = Signal()
    file_list_type = FileList
    preview_type = Preview

    def __init__(self, tool, defaults):
        super().__init__()
        self.key = tool.key
        self.clipboard_paths = set()
        self.parameters = tool.parameters(defaults)
        self.defaults = self.parameters.values()
        self.files = self.file_list_type(input_suffixes(), reorderable=self.key == "rename")
        self.preview = self.preview_type(self.key)
        self.output = OutputPanel(self, defaults["output"], self.changed.emit)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.splitter = WorkspaceSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.files)
        self.splitter.addWidget(self.preview)
        panel, settings_layout = section("圖片資訊" if self.key == "info" else "參數設定")
        metric(panel, "setMinimumWidth", 242)
        settings_layout.addWidget(scroll_area(self.parameters))
        self.splitter.addWidget(panel)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 5)
        self.splitter.setStretchFactor(2, 3)
        self.splitter.setSizes([345, 390, 285])
        self.columns = scroll_area(self.splitter)
        self.columns.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        layout.addWidget(self.columns, 1)
        layout.addWidget(self.output.widget)

        self.files.selected.connect(self.select_file)
        self.parameters.changed.connect(self.changed)

    def state(self):
        return {"parameters": self.parameters.values()}

    def restore(self, state):
        if isinstance(state, dict):
            self.parameters.set_values(state.get("parameters", {}))

    def validate_clipboard_destination(self, folder, copy=True):
        if any(entry.path in self.clipboard_paths for entry in self.files.model.entries):
            if not copy or not folder:
                raise ValueError("清單含剪貼簿暫存圖片。請選擇自訂輸出資料夾；重新命名時請使用複製模式。")
            destination = Path(folder).resolve()
            if any(destination == path.parent or path.parent in destination.parents for path in self.clipboard_paths):
                raise ValueError("請選擇剪貼簿暫存資料夾以外的輸出位置。")

    def update_global_defaults(self, old, new, reset=False):
        values = {}
        if self.key == "convert":
            values["format"] = new["format"]
        if self.key in ("convert", "compress"):
            values["quality"] = new["quality"]
        current = self.parameters.values()
        self.defaults.update(values)
        if reset:
            self.parameters.set_values(self.defaults)
        else:
            self.parameters.set_values({key: value for key, value in values.items() if current[key] == old[key]})
        if reset or self.output.field.text() == old["output"]:
            self.output.set_path(new["output"])
