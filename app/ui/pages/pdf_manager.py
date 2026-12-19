from uuid import uuid4

from PySide6.QtCore import QProcess, Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QMessageBox, QPlainTextEdit, QProgressBar, QVBoxLayout

from app.config.metrics import SMALL_GAP, metric, scaled
from app.core.pdf_runtime import BASE, MODELS, ROOT, VERSION, WINDOWS_X64, active_path
from app.core.pdf_setup import PdfSetup
from app.widgets.common import button, label, line, scroll_area, section


class EngineDialog(QDialog):
    def __init__(self, page):
        super().__init__(page)
        self.setWindowTitle("管理引擎")
        self.resize(scaled(580), scaled(600))
        self.engine = page.engine
        self.page = page
        self.setup = PdfSetup(self)
        self.setup.done.connect(self.completed)
        self.probe = None
        self.closing = False
        panel, layout = section()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_area(panel))
        self.rows = {}
        self.controls = {}
        self.locations = {}
        for kind, title, keys in (
            ("venv", "MinerU 本機引擎", ("venv",)),
            ("models", "本機模型 · 約 2.10 GB", tuple(MODELS)),
        ):
            layout.addWidget(label(title, "heading"))
            for key in keys:
                self.rows[key] = label("", "subheading", True)
                layout.addWidget(self.rows[key])
            path = self.locations[kind] = label("", "muted", True)
            path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(path)
            row = QHBoxLayout()
            metric(row, "setSpacing", SMALL_GAP)
            install, remove = button("安裝"), button("移除", "trash")
            self.controls[kind] = install, remove
            install.clicked.connect(lambda _, k=kind: self.request(k, False))
            remove.clicked.connect(lambda _, k=kind: self.request(k, True))
            row.addWidget(install)
            row.addWidget(remove)
            row.addStretch()
            layout.addLayout(row)
            layout.addWidget(line())
        self.device = label("", "subheading", True)
        layout.addWidget(self.device)
        layout.addWidget(label("使用本機解析，無須 API Key。下載與更新才需連線，不會上傳 PDF。", "muted", True))
        self.message = label("", "muted", True)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.message)
        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
        self.setup.message.connect(self.message.setText)
        self.setup.progress.connect(self.progress.setValue)
        self.setup.downloaded.connect(lambda key: self.rows[key].setText(f"{key} · 已驗證，等待啟用"))
        layout.addStretch()
        buttons = QHBoxLayout()
        notices = button("授權與來源")
        notices.clicked.connect(self.notices)
        buttons.addWidget(notices)
        buttons.addStretch()
        self.cancel = button("取消安裝")
        self.cancel.clicked.connect(self.stop)
        self.cancel.hide()
        buttons.addWidget(self.cancel)
        close = button("關閉")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.refresh()

    def refresh(self):
        self.paths = {}
        try:
            states = self.engine.status()
            for key, (_, text) in states.items():
                self.rows[key].setText(("MinerU" if key == "venv" else key) + " · " + text)
            for kind, (install, remove) in self.controls.items():
                path = self.paths[kind] = active_path(ROOT, kind)
                self.locations[kind].setText(str(path))
                install.setText("更新／修復" if path.exists() else ("安裝引擎" if kind == "venv" else "下載模型"))
                remove.setEnabled(path.exists())
                install.setEnabled(True)
        except (OSError, ValueError) as exc:
            self.message.setText(str(exc))
            self.lock_controls()
            return
        if not WINDOWS_X64:
            self.lock_controls()
            self.message.setText("PDF 擴充功能目前僅提供 Windows x64 Python 3.11 安裝清單。")
            return
        if self.page.batch.active or self.page.renderer is not None:
            self.lock_controls()
            self.message.setText("正在處理或預覽 PDF，請等工作完成後重新開啟管理視窗。")
        pref = self.page.parameters.device.currentText()
        self.device.setText(f"運算設定：{pref}　最近使用：{self.engine.last_device or '尚無紀錄'}")
        if all(ok for ok, _ in states.values()) and not self.page.batch.active:
            device = ("auto", "gpu", "cpu")[self.page.parameters.device.currentIndex()]
            self.device.setText(f"運算設定：{pref}　正在偵測本機裝置…")
            self.lock_controls()
            proc = self.probe = self.engine.worker("device", device)
            proc.finished.connect(self.probed)
            proc.errorOccurred.connect(lambda err: self.probed() if err == QProcess.ProcessError.FailedToStart else None)
            proc.start()

    def probed(self):
        proc = self.probe
        if proc is None:
            return
        self.probe = None
        result = bytes(proc.readAllStandardOutput()).decode("utf8", "replace").splitlines()
        actual = next((s[11:].strip() for s in result if s.startswith("ITB_DEVICE=")), "")
        errors = bytes(proc.readAllStandardError()).decode("utf8", "replace").strip().splitlines()
        proc.deleteLater()
        if self.closing:
            super().reject()
            return
        if not actual:
            actual = errors[-1][:150] if errors else "無法偵測，請檢查安裝"
        self.device.setText(f"運算設定：{self.page.parameters.device.currentText()}　實際選用：{actual}")
        if not self.page.batch.active and not self.page.renderer:
            for install, remove in self.controls.values():
                install.setEnabled(True)
                remove.setEnabled(True)

    def lock_controls(self):
        for install, remove in self.controls.values():
            install.setEnabled(False)
            remove.setEnabled(False)

    def notices(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("授權與來源")
        dialog.resize(scaled(680), scaled(490))
        view = QPlainTextEdit()
        view.setReadOnly(True)
        QVBoxLayout(dialog).addWidget(view)
        for name in ("mineru-engine.md", "MinerU-4.4.6-LICENSE.md", "mineru-dependencies.md"):
            try:
                view.appendPlainText((BASE / "docs" / name).read_text("utf8"))
            except OSError as exc:
                view.appendPlainText(str(exc))
        view.verticalScrollBar().setValue(0)
        dialog.exec()

    def request(self, kind, remove):
        old = self.paths[kind]
        title = "引擎" if kind == "venv" else "模型"
        destination = ROOT / (kind + "-" + uuid4().hex)
        if remove:
            prompt = f"將下列{title}移至資源回收筒？\n{old}\n\n移除後將暫停 PDF 解析。"
        else:
            source = (f"PyPI · MinerU {VERSION} 與固定版本依賴（總容量未確認）" if kind == "venv"
                      else "Hugging Face · 約 2.10 GB\n" + "\n".join(p["repo"] for p in MODELS.values()))
            prompt = f"下載並安裝本機 PDF 解析{title}？\n{source}\n\n安裝位置\n{destination}"
            if old.exists():
                prompt += f"\n\n驗證成功後，將舊{title}移至資源回收筒\n{old}"
            prompt += "\n\n僅安裝目前相容版本。授權條款請見「授權與來源」。"
        if QMessageBox.question(self, "確認操作", prompt, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            if remove:
                self.setup.remove(kind, old)
                self.completed(True, f"{title}已移至資源回收筒。")
                return
            self.lock_controls()
            self.cancel.show()
            self.cancel.setEnabled(True)
            self.progress.setRange(0, 100 if kind == "models" else 0)
            self.progress.setValue(0)
            self.progress.show()
            self.message.setText("準備下載…")
            for key in (MODELS if kind == "models" else ["venv"]):
                self.rows[key].setText(("MinerU" if key == "venv" else key) + " · 下載中")
            self.setup.start(kind, old, destination)
        except (OSError, ValueError) as exc:
            self.completed(False, str(exc))

    def completed(self, ok, text):
        self.progress.hide()
        self.cancel.hide()
        self.message.setText(text)
        if ok:
            self.engine.last_device = ""
        if self.closing:
            super().reject()
        else:
            self.refresh()

    def stop(self):
        self.cancel.setEnabled(False)
        self.message.setText("正在取消並清理暫存檔…")
        self.setup.cancel()

    def reject(self):
        if self.setup.process:
            self.closing = True
            self.stop()
        elif self.probe:
            self.closing = True
            self.probe.kill()
        else:
            super().reject()
