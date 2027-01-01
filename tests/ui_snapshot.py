"""第三阶段人工回读截图：只在临时数据库和临时预览目录里操作。"""

from __future__ import annotations

import shutil
import sys
import uuid
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PIL import Image, ImageDraw
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from database import Database
from image_utils import import_image
from tests.support import SCRATCH_ROOT
from ui.dialogs import DeleteCategoryDialog, MovePromptDialog
from ui.main_window import MainWindow

SCREENSHOT_DIR = Path(r"D:\干活\大肥鱼工作区\大肥鱼截屏")


def _save(widget, filename: str) -> None:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / filename
    if not widget.grab().save(str(path), "PNG"):
        raise RuntimeError(f"截图保存失败：{path}")
    print(path)


def _gradient(size: tuple[int, int], top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    width, height = size
    image = Image.new("RGB", size)
    draw = ImageDraw.Draw(image)
    for y in range(height):
        t = y / max(1, height - 1)
        color = tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        draw.line((0, y, width, y), fill=color)
    return image


def _dress_fixture(path: Path, size=(900, 1200)) -> None:
    width, height = size
    image = _gradient(size, (250, 225, 205), (224, 164, 143)).convert("RGBA")
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.ellipse((int(width * 0.54), int(height * 0.06), int(width * 1.18), int(height * 0.55)), fill=(255, 243, 212, 180))
    draw.ellipse((int(width * 0.05), int(height * 0.49), int(width * 0.27), int(height * 0.69)), fill=(240, 188, 170, 150))
    draw.polygon([(0.0 * width, 0.86 * height), (0.32 * width, 0.78 * height), (0.58 * width, 0.86 * height), (width, 0.8 * height), (width, height), (0, height)], fill=(188, 125, 112, 160))
    # 一件简化的法式茶歇裙剪影
    draw.polygon([(0.38 * width, 0.30 * height), (0.62 * width, 0.30 * height), (0.68 * width, 0.49 * height), (0.32 * width, 0.49 * height)], fill=(143, 48, 58, 255))
    draw.polygon([(0.32 * width, 0.48 * height), (0.68 * width, 0.48 * height), (0.86 * width, 0.9 * height), (0.14 * width, 0.9 * height)], fill=(164, 60, 66, 255))
    draw.polygon([(0.40 * width, 0.5 * height), (0.48 * width, 0.5 * height), (0.36 * width, 0.9 * height), (0.22 * width, 0.9 * height)], fill=(186, 82, 81, 255))
    draw.polygon([(0.57 * width, 0.5 * height), (0.65 * width, 0.5 * height), (0.81 * width, 0.9 * height), (0.67 * width, 0.9 * height)], fill=(127, 43, 55, 255))
    draw.ellipse((0.28 * width, 0.26 * height, 0.42 * width, 0.42 * height), fill=(151, 53, 61, 255))
    draw.ellipse((0.58 * width, 0.26 * height, 0.72 * width, 0.42 * height), fill=(151, 53, 61, 255))
    draw.rounded_rectangle((0.315 * width, 0.475 * height, 0.685 * width, 0.515 * height), radius=14, fill=(249, 222, 184, 255))
    draw.ellipse((0.46 * width, 0.28 * height, 0.54 * width, 0.33 * height), fill=(245, 203, 177, 255))
    for fx, fy in ((0.32, 0.68), (0.48, 0.75), (0.7, 0.65), (0.25, 0.82), (0.6, 0.84)):
        draw.ellipse((fx * width - 11, fy * height - 11, fx * width + 11, fy * height + 11), fill=(247, 218, 188, 230))
        draw.ellipse((fx * width - 4, fy * height - 4, fx * width + 4, fy * height + 4), fill=(214, 154, 78, 255))
    Image.alpha_composite(image, overlay).convert("RGB").save(path, format="PNG")


def _blouse_fixture(path: Path, size=(1200, 900)) -> None:
    width, height = size
    image = _gradient(size, (207, 225, 230), (130, 165, 181)).convert("RGBA")
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle((0.08 * width, 0.1 * height, 0.46 * width, 0.9 * height), radius=20, fill=(235, 244, 240, 165))
    draw.rounded_rectangle((0.54 * width, 0.2 * height, 0.9 * width, 0.9 * height), radius=20, fill=(64, 96, 112, 110))
    # 简化的白衬衫：袖子、躯干、领口与纽扣
    draw.polygon([(0.31 * width, 0.34 * height), (0.43 * width, 0.26 * height), (0.57 * width, 0.26 * height), (0.69 * width, 0.34 * height), (0.87 * width, 0.55 * height), (0.77 * width, 0.63 * height), (0.67 * width, 0.48 * height), (0.72 * width, 0.9 * height), (0.28 * width, 0.9 * height), (0.33 * width, 0.48 * height), (0.23 * width, 0.63 * height), (0.13 * width, 0.55 * height)], fill=(250, 247, 239, 252))
    draw.polygon([(0.43 * width, 0.26 * height), (0.5 * width, 0.42 * height), (0.38 * width, 0.36 * height)], fill=(221, 228, 226, 255))
    draw.polygon([(0.57 * width, 0.26 * height), (0.5 * width, 0.42 * height), (0.62 * width, 0.36 * height)], fill=(221, 228, 226, 255))
    draw.line((0.5 * width, 0.42 * height, 0.5 * width, 0.87 * height), fill=(208, 207, 196, 255), width=4)
    for fy in (0.5, 0.6, 0.7, 0.8):
        draw.ellipse((0.5 * width - 7, fy * height - 7, 0.5 * width + 7, fy * height + 7), fill=(172, 164, 148, 255))
    Image.alpha_composite(image, overlay).convert("RGB").save(path, format="PNG")


def _hanfu_fixture(path: Path, size=(1000, 1000)) -> None:
    width, height = size
    image = _gradient(size, (176, 211, 196), (86, 142, 143)).convert("RGBA")
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.ellipse((0.72 * width, 0.08 * height, 0.88 * width, 0.24 * height), fill=(250, 242, 208, 235))
    draw.polygon([(0, 0.66 * height), (0.22 * width, 0.42 * height), (0.44 * width, 0.68 * height), (0.64 * width, 0.48 * height), (0.86 * width, 0.68 * height), (width, 0.56 * height), (width, height), (0, height)], fill=(49, 105, 108, 160))
    draw.polygon([(0.34 * width, 0.3 * height), (0.66 * width, 0.3 * height), (0.8 * width, 0.5 * height), (0.76 * width, 0.88 * height), (0.24 * width, 0.88 * height), (0.2 * width, 0.5 * height)], fill=(232, 245, 236, 250))
    draw.polygon([(0.34 * width, 0.3 * height), (0.5 * width, 0.48 * height), (0.66 * width, 0.3 * height), (0.62 * width, 0.25 * height), (0.5 * width, 0.37 * height), (0.38 * width, 0.25 * height)], fill=(246, 250, 240, 255))
    draw.rounded_rectangle((0.27 * width, 0.41 * height, 0.73 * width, 0.47 * height), radius=18, fill=(201, 142, 95, 240))
    draw.line((0.5 * width, 0.48 * height, 0.5 * width, 0.86 * height), fill=(162, 193, 181, 240), width=5)
    Image.alpha_composite(image, overlay).convert("RGB").save(path, format="PNG")


def _lace_fixture(path: Path, size=(800, 1100)) -> None:
    width, height = size
    image = _gradient(size, (231, 220, 237), (165, 156, 191)).convert("RGBA")
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.ellipse((0.08 * width, 0.12 * height, 0.52 * width, 0.52 * height), fill=(246, 234, 225, 145))
    draw.polygon([(0.38 * width, 0.3 * height), (0.62 * width, 0.3 * height), (0.7 * width, 0.5 * height), (0.3 * width, 0.5 * height)], fill=(249, 246, 239, 250))
    draw.polygon([(0.3 * width, 0.5 * height), (0.7 * width, 0.5 * height), (0.84 * width, 0.86 * height), (0.16 * width, 0.86 * height)], fill=(246, 242, 235, 250))
    draw.polygon([(0.34 * width, 0.5 * height), (0.46 * width, 0.5 * height), (0.4 * width, 0.86 * height), (0.2 * width, 0.86 * height)], fill=(255, 253, 246, 255))
    draw.polygon([(0.56 * width, 0.5 * height), (0.66 * width, 0.5 * height), (0.8 * width, 0.86 * height), (0.6 * width, 0.86 * height)], fill=(231, 224, 225, 255))
    draw.ellipse((0.3 * width, 0.25 * height, 0.44 * width, 0.39 * height), fill=(249, 246, 239, 255))
    draw.ellipse((0.56 * width, 0.25 * height, 0.7 * width, 0.39 * height), fill=(249, 246, 239, 255))
    draw.rounded_rectangle((0.31 * width, 0.49 * height, 0.69 * width, 0.52 * height), radius=12, fill=(214, 181, 205, 255))
    Image.alpha_composite(image, overlay).convert("RGB").save(path, format="PNG")


def main() -> int:
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)

    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    root = SCRATCH_ROOT / f"snapshots-stage3-{uuid.uuid4().hex[:8]}"
    originals = root / "originals"
    originals.mkdir(parents=True)
    previews_dir = root / "data" / "previews"
    db = Database(root / "data" / "prompts.db")

    dress_source = originals / "法式碎花茶歇裙_参考例图.png"
    lace_source = originals / "白色蕾丝长裙_参考例图.png"
    blouse_source = originals / "通勤白衬衫_参考例图.png"
    hanfu_source = originals / "月白齐胸襦裙_参考例图.png"
    _dress_fixture(dress_source)
    _lace_fixture(lace_source)
    _blouse_fixture(blouse_source)
    _hanfu_fixture(hanfu_source)

    dress = db.create_category("连衣裙")
    top = db.create_category("上衣")
    hanfu = db.create_category("汉服")

    first_info = import_image(dress_source, previews_dir)
    first_prompt = db.create_prompt(dress, "法式碎花茶歇裙", *first_info)
    db.update_prompt_text(
        first_prompt,
        "一位年轻女性身穿奶油白底小雏菊碎花茶歇裙，方领、泡泡袖，"
        "腰间系浅杏色细缎带，站在午后法式街角的花店门前。\n\n"
        "柔和的侧逆光，胶片颗粒感，低饱和奶油色调，"
        "人物全身，环境人像，细节清晰。\n\n"
        "画面比例 3:4，自然姿态，微风轻轻吹动裙摆。",
    )
    second_info = import_image(lace_source, previews_dir)
    second_prompt = db.create_prompt(dress, "白色蕾丝长裙", *second_info)
    db.update_prompt_text(
        second_prompt,
        "白色蕾丝长裙，傍晚海边，柔和暖光，轻盈通透的夏日人像。",
    )
    no_image_prompt = db.create_prompt(dress, "待补图的白裙")
    db.update_prompt_text(no_image_prompt, "一条准备补例图的白色连衣裙，先记下提示词草稿。")
    third_info = import_image(blouse_source, previews_dir)
    blouse_prompt = db.create_prompt(top, "通勤白衬衫", *third_info)
    db.update_prompt_text(blouse_prompt, "干净的白色通勤衬衫，简约室内自然光，半身人像，清爽配色。")
    fourth_info = import_image(hanfu_source, previews_dir)
    db.create_prompt(hanfu, "月白齐胸襦裙", *fourth_info)
    db.set_category_pinned(hanfu, True)
    db.set_prompt_pinned(first_prompt, True)

    window = MainWindow(db, previews_dir=previews_dir)
    window.show()
    QTest.qWait(400)

    try:
        _save(window, "promptbook_stage3_home.png")

        window.open_category(dress)
        QTest.qWait(300)
        _save(window, "promptbook_stage3_sub_list.png")

        window.resize(900, 600)
        QTest.qWait(300)
        _save(window, "promptbook_stage3_sub_list_minimum.png")
        window.resize(1180, 760)
        QTest.qWait(300)

        window.sub_view.grid_button.click()
        QTest.qWait(350)
        _save(window, "promptbook_stage3_sub_grid.png")

        window.resize(900, 600)
        QTest.qWait(300)
        _save(window, "promptbook_stage3_sub_grid_minimum.png")
        window.resize(1180, 760)
        QTest.qWait(300)

        window._show_home()
        window.search_edit.setText("裙")
        QTest.qWait(320)
        _save(window, "promptbook_stage3_search.png")
        window.search_edit.clear()
        QTest.qWait(150)

        other_categories = [
            category
            for category in db.list_categories()
            if int(category["id"]) != int(dress)
        ]
        move_dialog = MovePromptDialog(
            window, "法式碎花茶歇裙", other_categories
        )
        move_dialog.show()
        if move_dialog.target_list.count() > 1:
            move_dialog.target_list.setCurrentRow(1)
        QTest.qWait(260)
        _save(move_dialog, "promptbook_stage3_move_dialog.png")
        move_dialog.reject()
        QTest.qWait(100)

        delete_dialog = DeleteCategoryDialog(
            window, "连衣裙", db.count_prompts(dress), other_categories
        )
        delete_dialog.show()
        if delete_dialog.target_combo.count() > 2:
            delete_dialog.target_combo.setCurrentIndex(2)
        QTest.qWait(260)
        _save(delete_dialog, "promptbook_stage3_delete_category_dialog.png")
        delete_dialog.reject()
        QTest.qWait(100)

        window.open_prompt(first_prompt)
        QTest.qWait(280)
        editor = window.detail_view.editor
        editor.setPlainText(
            editor.toPlainText() + "\n\n—— 这段还在编辑，搬家不会重置或覆盖。"
        )
        QTest.qWait(200)
        with patch("ui.main_window.ask_move_target", return_value=top):
            assert window._move_current_prompt()
        QTest.qWait(320)
        _save(window, "promptbook_stage3_detail_after_move.png")

        window.resize(900, 600)
        QTest.qWait(300)
        _save(window, "promptbook_stage3_detail_after_move_minimum.png")
    finally:
        if window._image_viewer is not None:
            window._image_viewer.close()
            window._image_viewer.deleteLater()
        window.hide()
        window.deleteLater()
        QTest.qWait(100)
        db.close()
        shutil.rmtree(root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
