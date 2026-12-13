import subprocess
import sys

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QBoxLayout, QCheckBox, QComboBox, QHBoxLayout, QInputDialog, QMessageBox, QVBoxLayout, QWidget,
)

from app.config.settings import OUTPUT_FORMATS, VERSION
from app.config.metrics import GAP, ZOOM_LEVELS, metric, scaled
from app.utils.paths import PROJECT_ROOT
from app.integration.explorer import ExplorerIntegration
from app.ui.window_actions import KEYS
from app.widgets.common import button, card, label, scroll_area
from app.widgets.output import folder_field
from app.widgets.parameters import Parameters


THEMES = {"跟隨系統": "system", "淺色": "light", "深色": "dark"}


class SettingsPage(QWidget):
    changed = Signal(dict)
    preset_save = Signal(str)
    preset_apply = Signal(str)
    preset_delete = Signal(str)
    reset_requested = Signal()

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        columns = QBoxLayout(QBoxLayout.Direction.LeftToRight, content)
        self.columns = columns
        metric(columns, "setContentsMargins", 0, 0, 8, 2)
        metric(columns, "setSpacing", GAP)
        left, right = QVBoxLayout(), QVBoxLayout()
        metric(left, "setSpacing", GAP)
        metric(right, "setSpacing", GAP)
        columns.addLayout(left, 1)
        columns.addLayout(right, 1)
        layout.addWidget(scroll_area(content))

        general, general_layout = card("外觀與偏好", margin=17)
        self.controls = Parameters()
        self.controls.choice("theme", "介面主題", THEMES)
        self.controls.choice("zoom", "介面縮放", tuple(f"{value}%" for value in ZOOM_LEVELS), "100%")
        self.controls.check("remember", "記憶上次使用設定", True)
        general_layout.addWidget(self.controls)
        left.addWidget(general)

        output, output_layout = card("預設輸出", margin=17)
        folder_row, self.output = folder_field(self, prompt="選擇預設輸出資料夾")
        caption = label("預設輸出資料夾", "muted")
        caption.setBuddy(self.output)
        output_layout.addWidget(caption)
        output_layout.addLayout(folder_row)
        clear = button("清除資料夾設定")
        clear.clicked.connect(self.output.clear)
        output_layout.addWidget(clear)
        self.output_controls = Parameters()
        self.output_controls.choice("format", "預設輸出格式", OUTPUT_FORMATS)
        self.output_controls.number("quality", "預設 JPG 畫質", 90, 1, 100, " %")
        output_layout.addWidget(self.output_controls)
        output_layout.addWidget(label("遇到同名圖片輸出時會自動加上編號。", "muted", True))
        left.addWidget(output)
        left.addStretch()

        presets, presets_layout = card("常用處理預設集", margin=17)
        presets_layout.addWidget(label("儲存目前各工具的參數，以便下次套用。", "muted", True))
        self.presets = QComboBox()
        self.presets.setAccessibleName("常用處理預設集")
        self.presets.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        presets_layout.addWidget(self.presets)
        preset_actions = QHBoxLayout()
        save_preset = button("儲存目前參數")
        self.apply = button("套用")
        self.delete = button("刪除")
        save_preset.clicked.connect(self.save_preset)
        self.apply.clicked.connect(lambda: self.preset_apply.emit(self.presets.currentText()))
        self.delete.clicked.connect(self.delete_preset)
        self.presets.currentIndexChanged.connect(self.enable_presets)
        for action in (save_preset, self.apply, self.delete):
            preset_actions.addWidget(action)
        preset_actions.addStretch()
        presets_layout.addLayout(preset_actions)
        right.addWidget(presets)

        system, system_layout = card("Windows 整合", margin=17)
        shortcut = button("建立桌面捷徑")
        shortcut.clicked.connect(self.create_shortcut)
        shortcut.setEnabled(sys.platform == "win32")
        system_layout.addWidget(shortcut)
        self.integration = QCheckBox("Windows 右鍵選單整合")
        self.integration.toggled.connect(self.set_integration)
        system_layout.addWidget(self.integration)
        self.integration_status = label("", "muted", True)
        system_layout.addWidget(self.integration_status)
        system_layout.addWidget(label("在「顯示其他選項」使用單張操作。多張可先在檔案總管複製，再貼到軟體。", "muted", True))
        right.addWidget(system)

        keyboard, keyboard_layout = card("快捷鍵", margin=17)
        for key, description in KEYS:
            keyboard_layout.addWidget(label(f"{key}　{description}", wrap=True))
        keyboard_layout.addWidget(label("文字欄位仍使用原有的複製、貼上、全選和復原。", "muted", True))
        left.addWidget(keyboard)

        about, about_layout = card("關於軟體", margin=17)
        about_layout.addWidget(label(f"Image Toolbox  ·  {VERSION}", "subheading"))
        about_layout.addWidget(label("Windows 本機圖片工具。", "muted", True))
        reset = button("恢復預設設定")
        reset.clicked.connect(self.reset)
        about_layout.addWidget(reset)
        right.addWidget(about)
        right.addStretch()

        self.loading = False
        self.controls.changed.connect(self.notify)
        self.output_controls.changed.connect(self.notify)
        self.output.textChanged.connect(self.notify)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_columns()

    def update_columns(self):
        direction = (QBoxLayout.Direction.TopToBottom if self.width() < scaled(630)
                     else QBoxLayout.Direction.LeftToRight)
        self.columns.setDirection(direction)

    def load(self, data):
        self.loading = True
        theme = next((title for title, key in THEMES.items() if key == data["theme"]), "跟隨系統")
        self.controls.set_values({"theme": theme, "remember": data["remember"], "zoom": f'{data["zoom"]}%'})
        self.output_controls.set_values(data)
        self.output.setText(data["output"])
        self.output.setToolTip(data["output"])
        self.load_presets(data["presets"])
        self.check_integration()
        self.loading = False

    def check_integration(self):
        state = "unavailable"
        if sys.platform == "win32":
            try:
                state = ExplorerIntegration().status()
            except OSError as error:
                self.integration_status.setText(str(error))
        else:
            self.integration_status.setText("此整合只適用 Windows。")
        self.integration.setEnabled(state != "unavailable")
        with QSignalBlocker(self.integration):
            self.integration.setChecked(state in ("enabled", "partial"))
        if state != "unavailable":
            self.integration_status.setText({
                "off": "目前未安裝。", "enabled": "已安裝於目前 Windows 帳戶。",
                "partial": "登錄項目不完整。可取消勾選移除，再重新啟用。",
            }[state])

    def set_integration(self, enabled):
        try:
            ExplorerIntegration().set_enabled(enabled)
        except OSError as error:
            QMessageBox.warning(self, "無法更新右鍵選單", str(error))
        self.check_integration()

    def notify(self, *_):
        if not self.loading:
            values = self.controls.values() | self.output_controls.values()
            values["theme"] = THEMES[values["theme"]]
            values["zoom"] = int(values["zoom"].rstrip("%"))
            values["output"] = self.output.text()
            self.output.setToolTip(values["output"])
            self.changed.emit(values)

    def load_presets(self, presets, selected=""):
        previous = selected or self.presets.currentText()
        self.presets.clear()
        self.presets.addItems(sorted(presets, key=str.casefold))
        self.presets.setPlaceholderText("尚無預設集")
        if previous in presets:
            self.presets.setCurrentText(previous)
        elif presets:
            self.presets.setCurrentIndex(0)
        self.enable_presets()

    def enable_presets(self, *_):
        enabled = self.presets.currentIndex() >= 0
        self.apply.setEnabled(enabled)
        self.delete.setEnabled(enabled)

    def save_preset(self):
        name, accepted = QInputDialog.getText(self, "儲存預設集", "預設集名稱")
        name = name.strip()
        if not accepted or not name:
            return
        exists = self.presets.findText(name) >= 0
        if not exists or self.confirm("取代預設集", f"要更新「{name}」的參數嗎？"):
            self.preset_save.emit(name)

    def delete_preset(self):
        name = self.presets.currentText()
        if self.confirm("刪除預設集", f"要刪除「{name}」嗎？"):
            self.preset_delete.emit(name)

    def reset(self):
        if self.confirm("恢復預設設定", "這會重設偏好與各工具參數，並清除已儲存的預設集。確定要繼續嗎？"):
            self.reset_requested.emit()

    def confirm(self, title, message):
        dialog = QMessageBox(QMessageBox.Icon.Question, title, message, parent=self)
        yes = dialog.addButton("確認", QMessageBox.ButtonRole.AcceptRole)
        no = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(no)
        dialog.exec()
        return dialog.clickedButton() is yes

    def create_shortcut(self):
        script = PROJECT_ROOT / "scripts" / "create_shortcut.ps1"
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                capture_output=True, text=True, errors="replace", check=False, timeout=15,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            QMessageBox.warning(self, "無法建立捷徑", str(error))
            return
        if result.returncode:
            QMessageBox.warning(self, "無法建立捷徑", result.stderr.strip() or "無法寫入 Windows 桌面。")
        else:
            QMessageBox.information(self, "桌面捷徑", "已建立 Image Toolbox 桌面捷徑。")
