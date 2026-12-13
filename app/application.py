import ctypes
from pathlib import Path
import sys
from tempfile import gettempdir

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from app.config.metrics import BODY_PT

from app.config.settings import VERSION, Settings
from app.ui.main_window import MainWindow
from app.utils.paths import ASSETS, PROJECT_ROOT
from app.integration.instance import SingleInstance
from app.integration.launch import parse_launch


def run():
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ImageToolbox.Desktop")
    app = QApplication([sys.argv[0]])
    configure_application(app)
    settings = Settings()
    try:
        request = parse_launch(sys.argv[1:])
        instance = SingleInstance(Path(settings.store.fileName()).parent, PROJECT_ROOT)
        if not instance.start_or_forward(request):
            return 0
    except (OSError, ValueError) as error:
        QMessageBox.warning(None, "Image Toolbox", str(error))
        return 1
    try:
        window = MainWindow(settings)
        window.actions.clipboard.recover_session(instance.name, gettempdir())
        instance.received.connect(window.actions.receive_launch)
        window.show()
        window.actions.receive_launch(request)
        return app.exec()
    finally:
        instance.close()


def configure_application(app):
    app.setApplicationName("Image Toolbox")
    app.setApplicationVersion(VERSION)
    app.setOrganizationName("Image Toolbox")
    app.setStyle("Fusion")
    QLocale.setDefault(QLocale("zh_TW"))
    translation = QTranslator(app)
    if translation.load("qtbase_zh_TW", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translation)
    app.setFont(QFont("Microsoft JhengHei", BODY_PT))
    app.setWindowIcon(QIcon(str(ASSETS / "icons" / "icon.ico")))
