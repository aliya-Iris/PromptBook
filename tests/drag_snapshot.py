"""实机截取拖动中的画面：只操作临时数据库，不写入任何用户数据。"""

from __future__ import annotations

import shutil
import sys
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from database import Database
from image_utils import import_image
from tests.support import SCRATCH_ROOT
from tests.ui_snapshot import (
    _blouse_fixture,
    _dress_fixture,
    _hanfu_fixture,
    _lace_fixture,
    _save,
)
from ui.main_window import MainWindow


def _press_center(handle) -> tuple[QPoint, QPoint]:
    local = handle.rect().center()
    start = handle.mapToGlobal(local)
    QTest.mousePress(
        handle,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        local,
    )
    QTest.qWait(40)
    return start, local


def _move_widget_center_to_pointer(
    handle, widget, start_global: QPoint, desired_center: QPoint
) -> QPoint:
    grab_offset = start_global - widget.mapToGlobal(QPoint(0, 0))
    target_pointer = (
        desired_center
        - QPoint(widget.width() // 2, widget.height() // 2)
        + grab_offset
    )
    QTest.mouseMove(handle, handle.mapFromGlobal(target_pointer), 40)
    QTest.qWait(160)
    return target_pointer


def _cancel(handle, pointer: QPoint) -> None:
    QTest.keyClick(handle, Qt.Key.Key_Escape)
    QTest.qWait(80)
    QTest.mouseRelease(
        handle,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        handle.mapFromGlobal(pointer),
    )
    QTest.qWait(120)


def main() -> int:
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)

    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    root = SCRATCH_ROOT / f"drag-snapshot-{uuid.uuid4().hex[:8]}"
    originals = root / "originals"
    originals.mkdir(parents=True)
    previews_dir = root / "data" / "previews"
    db = Database(root / "data" / "prompts.db")

    dress_source = originals / "法式碎花茶歇裙_参考例图.png"
    lace_source = originals / "白色蕾丝长裙_参考例图.png"
    hanfu_source = originals / "天青衬衫裙_参考例图.png"
    blouse_source = originals / "通勤白衬衫_参考例图.png"
    _dress_fixture(dress_source)
    _lace_fixture(lace_source)
    _hanfu_fixture(hanfu_source)
    _blouse_fixture(blouse_source)

    dress = db.create_category("连衣裙")
    top = db.create_category("上衣")
    lo = db.create_category("洛丽塔")
    coat = db.create_category("外套")
    hanfu = db.create_category("汉服")
    db.set_category_pinned(hanfu, True)

    pinned_prompt = db.create_prompt(
        dress, "法式碎花茶歇裙", *import_image(dress_source, previews_dir)
    )
    db.set_prompt_pinned(pinned_prompt, True)
    db.update_prompt_text(
        pinned_prompt,
        "奶油白底小雏菊碎花茶歇裙，方领、泡泡袖，腰间系浅杏色细缎带，午后法式街角，柔和侧逆光，胶片颗粒。",
    )
    db.create_prompt(
        dress, "白色蕾丝长裙", *import_image(lace_source, previews_dir)
    )
    db.create_prompt(dress, "待补图的白裙")
    db.create_prompt(
        dress, "天青衬衫裙", *import_image(hanfu_source, previews_dir)
    )

    window = MainWindow(db, previews_dir=previews_dir)
    window.show()
    QTest.qWait(450)

    try:
        # ---------- 主目录：纵向列表跟手拖动 ----------
        home = window.home_view
        coat_row = next(row for row in home.rows if row.category_id == coat)
        top_row = next(row for row in home.rows if row.category_id == top)
        start, _local = _press_center(coat_row.handle)
        desired_center = top_row.mapToGlobal(top_row.rect().center()) - QPoint(0, 40)
        pointer = _move_widget_center_to_pointer(
            coat_row.handle, coat_row, start, desired_center
        )
        QTest.qWait(180)
        _save(window, "promptbook_drag_home_mid.png")
        _cancel(coat_row.handle, pointer)

        # ---------- 次目录横向列表：跟手拖动 ----------
        window.open_category(dress)
        QTest.qWait(350)
        sub = window.sub_view
        rows = {row.title_label.text(): row for row in sub.rows}
        dragged = rows["天青衬衫裙"]
        target_slot = rows["待补图的白裙"]
        start, _local = _press_center(dragged.handle)
        desired_center = target_slot.mapToGlobal(target_slot.rect().center()) - QPoint(0, 40)
        pointer = _move_widget_center_to_pointer(
            dragged.handle, dragged, start, desired_center
        )
        QTest.qWait(180)
        _save(window, "promptbook_drag_sub_list_mid.png")
        _cancel(dragged.handle, pointer)

        # ---------- 次目录卡片网格：双向跟手 + 实时让位 ----------
        window.sub_view.grid_button.click()
        QTest.qWait(450)
        cards = {row.title_label.text(): row for row in window.sub_view.rows}
        dragged = cards["天青衬衫裙"]
        target_slot = cards["待补图的白裙"]
        start, _local = _press_center(dragged.handle)
        desired_center = target_slot.mapToGlobal(target_slot.rect().center()) - QPoint(65, 42)
        pointer = _move_widget_center_to_pointer(
            dragged.handle, dragged, start, desired_center
        )
        QTest.qWait(180)
        _save(window, "promptbook_drag_grid_mid.png")
        _cancel(dragged.handle, pointer)
    finally:
        window.hide()
        window.deleteLater()
        QTest.qWait(100)
        db.close()
        shutil.rmtree(root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
