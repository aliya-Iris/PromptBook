"""第 4 阶段主题截图：在临时数据库里分别拍深色与浅色界面。"""

from __future__ import annotations

import shutil
import sys
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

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
from ui.dialogs import (
    DeleteCategoryDialog,
    MovePromptDialog,
    PromptEditDialog,
    build_unsaved_box,
)
from ui.main_window import MainWindow


def _fixture(root: Path):
    originals = root / "originals"
    originals.mkdir(parents=True)
    previews = root / "data" / "previews"
    db = Database(root / "data" / "prompts.db")
    dress_source = originals / "法式碎花茶歇裙_参考例图.png"
    lace_source = originals / "白色蕾丝长裙_参考例图.png"
    hanfu_source = originals / "月白齐胸襦裙_参考例图.png"
    blouse_source = originals / "通勤白衬衫_参考例图.png"
    _dress_fixture(dress_source)
    _lace_fixture(lace_source)
    _hanfu_fixture(hanfu_source)
    _blouse_fixture(blouse_source)

    dress = db.create_category("连衣裙")
    top = db.create_category("上衣")
    hanfu = db.create_category("汉服")
    db.set_category_pinned(hanfu, True)
    first_info = import_image(dress_source, previews)
    first = db.create_prompt(dress, "法式碎花茶歇裙", *first_info)
    db.update_prompt_text(
        first,
        "一位年轻女性身穿奶油白底小雏菊碎花茶歇裙，方领、泡泡袖，"
        "腰间系浅杏色细缎带，站在午后法式街角的花店门前。\n\n"
        "柔和的侧逆光，胶片颗粒感，低饱和奶油色调，"
        "人物全身，环境人像，细节清晰。\n\n"
        "画面比例 3:4，自然姿态，微风轻轻吹动裙摆。",
    )
    second_info = import_image(lace_source, previews)
    second = db.create_prompt(dress, "白色蕾丝长裙", *second_info)
    db.update_prompt_text(
        second, "白色蕾丝长裙，傍晚海边，柔和暖光，轻盈通透的夏日人像。"
    )
    no_image = db.create_prompt(dress, "待补图的白裙")
    db.update_prompt_text(no_image, "一条准备补例图的白色连衣裙，先记下提示词草稿。")
    third_info = import_image(blouse_source, previews)
    blouse = db.create_prompt(top, "通勤白衬衫", *third_info)
    db.update_prompt_text(blouse, "干净的白色通勤衬衫，简约室内自然光，半身人像。")
    fourth_info = import_image(hanfu_source, previews)
    db.create_prompt(hanfu, "月白齐胸襦裙", *fourth_info)
    db.set_prompt_pinned(first, True)
    return db, previews, dict(
        dress=dress,
        top=top,
        hanfu=hanfu,
        first=first,
        first_info=first_info,
    )


def _capture_dialogs(window, theme: str, info: dict, categories: list[dict]) -> None:
    box, *_ = build_unsaved_box(window, "法式碎花茶歇裙")
    box.show()
    QTest.qWait(160)
    _save(box, f"promptbook_stage4_{theme}_unsaved_dialog.png")
    box.close()
    QTest.qWait(80)

    others = [cat for cat in categories if int(cat["id"]) != info["dress"]]
    move = MovePromptDialog(window, "法式碎花茶歇裙", others)
    move.show()
    if move.target_list.count():
        move.target_list.setCurrentRow(0)
    QTest.qWait(160)
    _save(move, f"promptbook_stage4_{theme}_move_dialog.png")
    move.reject()
    QTest.qWait(80)

    delete = DeleteCategoryDialog(
        window, "连衣裙", 3, others
    )
    delete.show()
    if delete.target_combo.count() > 1:
        delete.target_combo.setCurrentIndex(1)
    QTest.qWait(160)
    _save(delete, f"promptbook_stage4_{theme}_delete_dialog.png")
    delete.reject()
    QTest.qWait(80)

    edit = PromptEditDialog(
        window,
        mode="edit",
        previews_dir=info["previews_dir"],
        initial_title="法式碎花茶歇裙",
        current_preview=info["first_info"][0],
        current_original_path=info["first_info"][1],
        current_original_filename=info["first_info"][2],
    )
    edit.show()
    QTest.qWait(160)
    _save(edit, f"promptbook_stage4_{theme}_edit_dialog.png")
    edit.reject()
    QTest.qWait(80)


def main() -> int:
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    root = SCRATCH_ROOT / f"theme-snapshot-{uuid.uuid4().hex[:8]}"
    root.mkdir(parents=True)
    db, previews, info = _fixture(root)
    info["previews_dir"] = previews
    window = MainWindow(db, previews_dir=previews)
    window.show()
    QTest.qWait(450)
    try:
        _save(window, "promptbook_stage4_dark_home.png")
        _capture_dialogs(window, "dark", info, db.list_categories())

        window.open_category(info["dress"])
        QTest.qWait(300)
        _save(window, "promptbook_stage4_dark_sub_list.png")
        window.sub_view.grid_button.click()
        QTest.qWait(350)
        _save(window, "promptbook_stage4_dark_sub_grid.png")

        window.open_prompt(info["first"])
        QTest.qWait(280)
        window.detail_view.editor.setPlainText(
            window.detail_view.editor.toPlainText()
            + "\n\n—— 这段草稿还没有保存，切换主题也不会丢。"
        )
        QTest.qWait(180)
        _save(window, "promptbook_stage4_dark_detail_dirty.png")

        # 切换浅色：正文与未保存状态必须原样保留。
        window.theme_button.click()
        QTest.qWait(450)
        _save(window, "promptbook_stage4_light_detail_dirty.png")
        _capture_dialogs(window, "light", info, db.list_categories())

        window.detail_view.save_button.click()
        QTest.qWait(200)
        _save(window, "promptbook_stage4_light_detail_saved.png")
        window.go_home()
        QTest.qWait(300)
        _save(window, "promptbook_stage4_light_home.png")

        window.open_category(info["dress"])
        QTest.qWait(300)
        if window.sub_view.view_mode != "list":
            window.sub_view.list_button.click()
            QTest.qWait(300)
        _save(window, "promptbook_stage4_light_sub_list.png")
        window.resize(900, 600)
        QTest.qWait(300)
        _save(window, "promptbook_stage4_light_sub_list_minimum.png")
        window.resize(1180, 760)
        QTest.qWait(250)
        # 新窗口沿用浅色主题；打开次目录时使用保存的 grid 模式。
        window.sub_view.grid_button.click()
        QTest.qWait(350)
        _save(window, "promptbook_stage4_light_sub_grid.png")

        window._show_home()
        window.search_edit.setText("裙")
        QTest.qWait(350)
        _save(window, "promptbook_stage4_light_search.png")
        window.search_edit.clear()
        QTest.qWait(120)

        # 独立的空库窗口：检查两种主题的空状态。
        empty_root = root / "empty"
        empty_root.mkdir()
        empty_db = Database(empty_root / "prompts.db")
        empty_db.set_setting("theme", "dark")
        empty_window = MainWindow(empty_db, previews_dir=empty_root / "previews")
        empty_window.show()
        QTest.qWait(350)
        _save(empty_window, "promptbook_stage4_dark_home_empty.png")
        empty_window.theme_button.click()
        QTest.qWait(350)
        _save(empty_window, "promptbook_stage4_light_home_empty.png")
        empty_window.search_edit.setText("找不到的关键词xyz")
        QTest.qWait(300)
        _save(empty_window, "promptbook_stage4_light_search_empty.png")
        empty_window.search_edit.clear()
        empty_window.hide()
        empty_window.deleteLater()
        empty_db.close()
        QTest.qWait(120)

        # 超长名称边界：浅色主题下确认首页、次目录页和详情页的省略号截断。
        long_category = "超长主目录名称：" + "洛可可宫廷风茶歇礼服与配饰灵感" * 3
        long_title = "超长次目录标题：" + "暮色花园里的层叠薄纱与缎面蝴蝶结" * 4
        long_filename = "超长原图片文件名_" + "奶油白蕾丝刺绣细节参考" * 8 + ".png"
        long_category_id = db.create_category(long_category)
        long_prompt_id = db.create_prompt(
            long_category_id,
            long_title,
            "不存在的预览文件.jpg",
            r"C:\很长的来源路径",
            long_filename,
        )
        window._show_home()
        window.home_view.refresh(db.list_categories())
        QTest.qWait(250)
        _save(window, "promptbook_stage4_light_long_home.png")
        window.open_category(long_category_id)
        QTest.qWait(300)
        if window.sub_view.view_mode != "list":
            window.sub_view.list_button.click()
            QTest.qWait(300)
        _save(window, "promptbook_stage4_light_long_sub_list.png")
        window.open_prompt(long_prompt_id)
        QTest.qWait(350)
        _save(window, "promptbook_stage4_light_long_detail.png")
    finally:
        window.hide()
        window.deleteLater()
        QTest.qWait(100)
        db.close()
        shutil.rmtree(root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
