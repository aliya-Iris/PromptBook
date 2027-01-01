"""喵鲸魔导书（PromptBook）桌面入口。"""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Sequence

from PySide6.QtCore import QLibraryInfo, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from database import Database, get_resource_path
from ui.dialogs import show_warning
from ui.main_window import APP_TITLE, MainWindow

APP_USER_MODEL_ID = "PromptBook.DesktopApp"


def main(argv: Sequence[str] | None = None) -> int:
    if sys.platform == "win32":
        # Windows 用显式 AppUserModelID 把任务栏按钮归到本程序，而不是 python/pythonw。
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            APP_USER_MODEL_ID
        )

    app = QApplication(list(argv) if argv is not None else sys.argv)
    app.setApplicationName("PromptBook")
    app.setApplicationDisplayName(APP_TITLE)
    icon_path = get_resource_path("assets/icon.png")
    if not icon_path.is_file():
        icon_path = get_resource_path("assets/app.ico")
    app.setWindowIcon(QIcon(str(icon_path)))

    translator = QTranslator(app)
    translations_path = QLibraryInfo.path(
        QLibraryInfo.LibraryPath.TranslationsPath
    )
    if translator.load("qtbase_zh_CN", translations_path):
        app.installTranslator(translator)

    try:
        database = Database()
    except Exception as exc:  # 数据库目录不可写等情况要在窗口出现前说明
        show_warning(None, "启动失败", f"无法准备数据目录或数据库：\n{exc}")
        return 1

    window = MainWindow(database)
    if window.start_maximized:
        window.showMaximized()
    else:
        window.show()
    try:
        return app.exec()
    finally:
        database.close()


if __name__ == "__main__":
    raise SystemExit(main())
