from __future__ import annotations

import os
import sqlite3
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from database import Database
from image_utils import import_image, preview_path
from tests.support import make_scratch_dir, remove_scratch_dir
from ui.dialogs import DeleteCategoryDecision, PromptEditDialog, PromptEditResult
from ui.image_viewer import ImageViewerDialog
from ui.image_widgets import cover_pixmap, fit_pixmap
from ui.main_window import MainWindow


APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)


def _events() -> None:
    APP.processEvents()


def _breadcrumb_texts(window: MainWindow) -> list[str]:
    layout = window.breadcrumb_layout
    widgets = [layout.itemAt(i).widget() for i in range(layout.count())]
    return [widget.text() for widget in widgets if widget is not None]


class Stage2UITests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, self.root)
        self.sources = self.root / "sources"
        self.sources.mkdir()
        self.previews = self.root / "data" / "previews"
        self.db = Database(self.root / "data" / "prompts.db")
        self.addCleanup(self.db.close)
        self.win = MainWindow(self.db, previews_dir=self.previews)
        self.addCleanup(self._dispose)
        self.win.show()
        _events()

    def _dispose(self) -> None:
        viewer = getattr(self.win, "_image_viewer", None)
        if viewer is not None:
            viewer.close()
            viewer.deleteLater()
        self.win.hide()
        self.win.deleteLater()
        _events()

    def _source(
        self,
        filename: str,
        size: tuple[int, int] = (240, 160),
        color: tuple[int, int, int] = (190, 110, 80),
    ):
        path = self.sources / filename
        Image.new("RGB", size, color).save(path, format="PNG")
        return path

    def _add_prompt(
        self,
        category_id: int,
        title: str,
        source=None,
        prompt_text: str = "",
    ) -> int:
        if source is not None:
            image_info = import_image(source, self.previews)
            prompt_id = self.db.create_prompt(category_id, title, *image_info)
        else:
            prompt_id = self.db.create_prompt(category_id, title)
        if prompt_text:
            self.db.update_prompt_text(prompt_id, prompt_text)
        return prompt_id

    def _preview_files(self) -> set[str]:
        if not self.previews.exists():
            return set()
        return {path.name for path in self.previews.glob("*.jpg")}

    # ---------- 新建 / 编辑次目录弹窗 ----------

    def test_new_prompt_dialog_allows_no_image_and_validates_title(self) -> None:
        dialog = PromptEditDialog(
            self.win, mode="create", previews_dir=self.previews
        )
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        _events()

        self.assertEqual(dialog.windowTitle(), "新建次目录")
        self.assertEqual(dialog.ok_button.text(), "保存")
        self.assertEqual(dialog.cancel_button.text(), "取消")
        self.assertEqual(dialog.choose_button.text(), "选择图片")
        self.assertEqual(dialog.preview_label.text(), "未配图")
        self.assertEqual(dialog.filename_label.text(), "未配图")
        self.assertIn("不选图片也可以保存", dialog.image_hint.text())

        dialog.accept()
        _events()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.result_data, None)
        self.assertFalse(dialog.title_error.isHidden())
        self.assertIn("不能为空", dialog.title_error.text())

        dialog.title_edit.setText("  无图条目  ")
        _events()
        self.assertTrue(dialog.title_error.isHidden())
        dialog.accept()
        _events()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.result_data, PromptEditResult(title="无图条目"))
        self.assertEqual(self._preview_files(), set())

    def test_prompt_dialog_selects_preview_then_cancel_cleans_pending(self) -> None:
        first_source = self._source("第一张.png", color=(180, 70, 50))
        second_source = self._source("第二张.png", color=(60, 120, 190))
        dialog = PromptEditDialog(
            self.win, mode="create", previews_dir=self.previews
        )
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        _events()

        with patch(
            "ui.dialogs.QFileDialog.getOpenFileName",
            return_value=(str(first_source), "图片文件"),
        ) as choose:
            dialog.choose_button.click()
            _events()
        self.assertEqual(choose.call_args.args[1], "选择图片")
        for suffix in ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.bmp"):
            self.assertIn(suffix, choose.call_args.args[3])
        self.assertIsNotNone(dialog._pending_image)
        first_preview = dialog._pending_image[0]
        self.assertEqual(self._preview_files(), {first_preview})
        self.assertFalse(dialog.preview_label.pixmap().isNull())
        self.assertEqual(dialog.filename_label.text(), "第一张.png")
        self.assertIn("保存", dialog.image_hint.text())

        with patch(
            "ui.dialogs.QFileDialog.getOpenFileName",
            return_value=(str(second_source), "图片文件"),
        ):
            dialog.choose_button.click()
            _events()
        self.assertIsNotNone(dialog._pending_image)
        second_preview = dialog._pending_image[0]
        self.assertNotEqual(first_preview, second_preview)
        self.assertEqual(self._preview_files(), {second_preview})
        self.assertFalse((self.previews / first_preview).exists())
        self.assertEqual(dialog.filename_label.text(), "第二张.png")
        self.assertFalse(dialog.preview_label.pixmap().isNull())

        dialog.title_edit.setText("带图新条目")
        dialog.accept()
        _events()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        result = dialog.result_data
        self.assertEqual(result.title, "带图新条目")
        self.assertEqual(result.new_image[0], second_preview)
        self.assertTrue((self.previews / second_preview).is_file())
        # 正常使用时所有权已交给主窗口；这个孤立测试自行清理。
        (self.previews / second_preview).unlink()

    def test_prompt_dialog_edit_cancel_and_bad_file_keep_existing_preview(self) -> None:
        old_source = self._source("旧图.png", color=(90, 150, 100))
        old_preview, old_path, old_name = import_image(old_source, self.previews)
        new_source = self._source("新图.png", color=(140, 80, 170))
        corrupt = self.sources / "损坏.png"
        corrupt.write_bytes(b"not a real image")
        dialog = PromptEditDialog(
            self.win,
            mode="edit",
            previews_dir=self.previews,
            initial_title="旧标题",
            current_preview=old_preview,
            current_original_path=old_path,
            current_original_filename=old_name,
        )
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        _events()
        self.assertEqual(dialog.filename_label.text(), "旧图.png")
        self.assertFalse(dialog.preview_label.pixmap().isNull())
        self.assertEqual(dialog.title_edit.text(), "旧标题")

        with patch(
            "ui.dialogs.QFileDialog.getOpenFileName",
            return_value=(str(new_source), "图片文件"),
        ):
            dialog.choose_button.click()
            _events()
        pending = dialog._pending_image[0]
        self.assertEqual(self._preview_files(), {old_preview, pending})
        self.assertTrue((self.previews / old_preview).exists())
        self.assertEqual(dialog.filename_label.text(), "新图.png")

        with patch(
            "ui.dialogs.QFileDialog.getOpenFileName",
            return_value=(str(corrupt), "图片文件"),
        ), patch("ui.dialogs.show_warning") as warning:
            dialog.choose_button.click()
            _events()
        warning.assert_called_once()
        self.assertEqual(warning.call_args.args[1], "图片无法使用")
        self.assertEqual(dialog._pending_image[0], pending)
        self.assertEqual(self._preview_files(), {old_preview, pending})
        self.assertEqual(dialog.filename_label.text(), "新图.png")

        dialog.reject()
        _events()
        self.assertEqual(self._preview_files(), {old_preview})
        self.assertTrue((self.previews / old_preview).exists())
        self.assertIsNone(dialog.result_data)

    # ---------- 新建与详情页分栏 ----------

    def test_create_without_and_with_image_then_detail_metadata_and_ratio(self) -> None:
        category_id = self.db.create_category("连衣裙")
        self.win.open_category(category_id)

        with patch(
            "ui.main_window.ask_for_prompt",
            return_value=PromptEditResult(title="未配图条目"),
        ) as ask:
            self.win.sub_view.new_button.click()
            _events()
        ask.assert_called_once()
        self.assertEqual(ask.call_args.kwargs["mode"], "create")
        self.assertEqual(ask.call_args.kwargs["previews_dir"], self.previews)
        first = self.db.list_prompts(category_id)[0]
        self.assertEqual(first["preview_filename"], "")
        self.assertEqual(first["original_path"], "")
        self.assertEqual(first["original_filename"], "")
        self.assertEqual(self._preview_files(), set())
        first_thumb = self.win.sub_view.rows[0].thumbnail_label
        self.assertEqual(first_thumb.text(), "未配图")
        self.assertTrue(first_thumb.pixmap().isNull())

        self.win.sub_view.rows[0].open_button.click()
        _events()
        detail = self.win.detail_view
        self.assertEqual(self.win.current_page, "detail")
        self.assertFalse(detail.has_preview)
        self.assertIs(detail.image_stack.currentWidget(), detail.image_placeholder)
        self.assertEqual(detail.placeholder_title.text(), "暂未设置例图")
        self.assertTrue(detail.choose_image_button.isEnabled())
        self.assertTrue(detail.filename_label.isHidden())
        self.assertTrue(detail.path_label.isHidden())
        self.assertEqual(detail.title_label.text(), "未配图条目")
        self.assertTrue(self.win.go_back())
        _events()

        # 原图在生成预览后被移走；界面仍必须只靠预览文件显示缩略图和大图。
        source = self._source("完整例图.png", size=(320, 180), color=(210, 90, 70))
        image_info = import_image(source, self.previews)
        source.unlink()
        with patch(
            "ui.main_window.ask_for_prompt",
            return_value=PromptEditResult(title="带图条目", new_image=image_info),
        ):
            self.win.sub_view.new_button.click()
            _events()
        prompts = self.db.list_prompts(category_id)
        second = prompts[1]
        self.assertEqual(
            (
                second["preview_filename"],
                second["original_path"],
                second["original_filename"],
            ),
            image_info,
        )
        second_thumb = self.win.sub_view.rows[1].thumbnail_label
        self.assertFalse(second_thumb.pixmap().isNull())
        self.assertEqual(second_thumb.toolTip(), "完整例图.png")

        self.win.sub_view.rows[1].open_button.click()
        _events()
        self.assertTrue(detail.has_preview)
        self.assertIs(detail.image_stack.currentWidget(), detail.image_display)
        self.assertFalse(detail.image_display.pixmap().isNull())
        self.assertEqual(detail.filename_label.text(), "完整例图.png")
        self.assertEqual(detail.path_label.text(), image_info[1])
        self.assertFalse(detail.filename_label.isHidden())
        self.assertFalse(detail.path_label.isHidden())
        self.assertEqual(detail.title_label.text(), "带图条目")
        self.assertEqual(detail.edit_info_button.text(), "编辑信息")
        self.assertEqual(detail.change_image_button.text(), "换图")

        sizes = detail.splitter.sizes()
        self.assertEqual(len(sizes), 2)
        self.assertGreater(sizes[0], 0)
        self.assertGreater(sizes[1], 0)
        self.assertAlmostEqual(sizes[0] / sum(sizes), 0.42, delta=0.03)

    def test_pixmap_helpers_fit_completely_and_cover_without_distortion(self) -> None:
        source = QPixmap(400, 200)
        source.fill(QColor("#336699"))
        fitted = fit_pixmap(source, QSize(112, 84), 1.0)
        self.assertEqual((fitted.width(), fitted.height()), (112, 56))
        covered = cover_pixmap(source, QSize(112, 84), 1.0)
        self.assertEqual((covered.width(), covered.height()), (112, 84))
        scaled = covered.deviceIndependentSize()
        self.assertAlmostEqual(scaled.width(), 112.0)
        self.assertAlmostEqual(scaled.height(), 84.0)

    # ---------- 详情页换图与保真 ----------

    def test_placeholder_choose_and_change_button_share_quick_replace_flow(self) -> None:
        category_id = self.db.create_category("连衣裙")
        prompt_id = self._add_prompt(
            category_id, "法式碎花", prompt_text="数据库中的旧正文"
        )
        self.win.open_prompt(prompt_id)
        _events()
        detail = self.win.detail_view
        self.assertFalse(detail.has_preview)
        detail.editor.setPlainText("正在编辑、还没保存的正文")
        _events()
        self.assertTrue(detail.has_unsaved_changes())

        first_source = self._source("第一版.png", color=(200, 100, 60))
        with patch(
            "ui.main_window.QFileDialog.getOpenFileName",
            return_value=(str(first_source), "图片文件"),
        ) as file_dialog:
            detail.choose_image_button.click()
            _events()
        self.assertEqual(file_dialog.call_args.args[1], "选择图片")
        self.assertIn("*.png", file_dialog.call_args.args[3])
        first_row = self.db.get_prompt(prompt_id)
        first_preview = first_row["preview_filename"]
        self.assertEqual(self._preview_files(), {first_preview})
        self.assertEqual(first_row["original_filename"], "第一版.png")
        self.assertEqual(first_row["original_path"], str(first_source.resolve()))
        self.assertEqual(first_row["prompt_text"], "数据库中的旧正文")
        self.assertTrue(detail.has_preview)
        self.assertIs(detail.image_stack.currentWidget(), detail.image_display)
        self.assertEqual(detail.filename_label.text(), "第一版.png")
        self.assertEqual(detail.path_label.text(), str(first_source.resolve()))
        self.assertEqual(detail.editor.toPlainText(), "正在编辑、还没保存的正文")
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(detail.status_label.text(), "● 未保存")

        second_source = self._source("第二版.png", color=(80, 170, 130))
        with patch(
            "ui.main_window.QFileDialog.getOpenFileName",
            return_value=(str(second_source), "图片文件"),
        ) as file_dialog:
            detail.change_image_button.click()
            _events()
        self.assertEqual(file_dialog.call_count, 1)
        second_row = self.db.get_prompt(prompt_id)
        second_preview = second_row["preview_filename"]
        self.assertNotEqual(first_preview, second_preview)
        self.assertEqual(self._preview_files(), {second_preview})
        self.assertFalse((self.previews / first_preview).exists())
        self.assertTrue((self.previews / second_preview).is_file())
        self.assertEqual(second_row["original_filename"], "第二版.png")
        self.assertEqual(second_row["original_path"], str(second_source.resolve()))
        self.assertEqual(second_row["prompt_text"], "数据库中的旧正文")
        self.assertEqual(detail.preview_filename, second_preview)
        self.assertEqual(detail.filename_label.text(), "第二版.png")
        self.assertEqual(detail.path_label.text(), str(second_source.resolve()))
        self.assertEqual(detail.editor.toPlainText(), "正在编辑、还没保存的正文")
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(detail.status_label.text(), "● 未保存")

        detail.save_button.click()
        _events()
        final_row = self.db.get_prompt(prompt_id)
        self.assertEqual(final_row["prompt_text"], "正在编辑、还没保存的正文")
        self.assertEqual(final_row["preview_filename"], second_preview)
        self.assertEqual(final_row["original_filename"], "第二版.png")
        self.assertFalse(detail.has_unsaved_changes())
        self.assertEqual(detail.status_label.text(), "已保存")

    def test_quick_replace_cancel_or_corrupt_file_keeps_old_image_and_dirty_text(self) -> None:
        category_id = self.db.create_category("连衣裙")
        old_source = self._source("旧图.png", color=(100, 150, 200))
        prompt_id = self._add_prompt(
            category_id, "法式碎花", old_source, prompt_text="原已保存正文"
        )
        self.win.open_prompt(prompt_id)
        _events()
        detail = self.win.detail_view
        old_row = self.db.get_prompt(prompt_id)
        old_preview = old_row["preview_filename"]
        detail.editor.setPlainText("改到一半的正文")
        _events()

        with patch(
            "ui.main_window.QFileDialog.getOpenFileName", return_value=("", "")
        ), patch("ui.main_window.show_warning") as warning:
            detail.change_image_button.click()
            _events()
        warning.assert_not_called()
        self.assertEqual(self.db.get_prompt(prompt_id), old_row)
        self.assertEqual(self._preview_files(), {old_preview})
        self.assertTrue((self.previews / old_preview).is_file())
        self.assertEqual(detail.preview_filename, old_preview)
        self.assertEqual(detail.filename_label.text(), "旧图.png")
        self.assertEqual(detail.editor.toPlainText(), "改到一半的正文")
        self.assertTrue(detail.has_unsaved_changes())

        corrupt = self.sources / "坏图.png"
        corrupt.write_bytes(b"still not an image")
        with patch(
            "ui.main_window.QFileDialog.getOpenFileName",
            return_value=(str(corrupt), "图片文件"),
        ), patch("ui.main_window.show_warning") as warning:
            detail.change_image_button.click()
            _events()
        warning.assert_called_once()
        self.assertEqual(warning.call_args.args[1], "图片无法使用")
        self.assertEqual(self.db.get_prompt(prompt_id), old_row)
        self.assertEqual(self._preview_files(), {old_preview})
        self.assertTrue((self.previews / old_preview).is_file())
        self.assertEqual(detail.preview_filename, old_preview)
        self.assertEqual(detail.filename_label.text(), "旧图.png")
        self.assertEqual(detail.editor.toPlainText(), "改到一半的正文")
        self.assertTrue(detail.has_unsaved_changes())

    def test_quick_replace_db_failure_rolls_back_new_preview_keeps_old(self) -> None:
        category_id = self.db.create_category("连衣裙")
        old_source = self._source("旧图.png", color=(120, 140, 100))
        prompt_id = self._add_prompt(
            category_id, "法式碎花", old_source, prompt_text="已保存正文"
        )
        self.win.open_prompt(prompt_id)
        _events()
        detail = self.win.detail_view
        old_row = self.db.get_prompt(prompt_id)
        old_preview = old_row["preview_filename"]
        detail.editor.setPlainText("编辑框里不能丢的内容")
        _events()
        new_source = self._source("新图.png", color=(170, 80, 160))

        with patch(
            "ui.main_window.QFileDialog.getOpenFileName",
            return_value=(str(new_source), "图片文件"),
        ), patch.object(
            self.db,
            "update_prompt_image",
            side_effect=sqlite3.OperationalError("数据库被锁住"),
        ), patch("ui.main_window.show_warning") as warning:
            detail.change_image_button.click()
            _events()
        warning.assert_called_once()
        self.assertEqual(warning.call_args.args[1], "换图失败")
        self.assertEqual(self.db.get_prompt(prompt_id), old_row)
        self.assertEqual(self._preview_files(), {old_preview})
        self.assertTrue((self.previews / old_preview).is_file())
        self.assertEqual(detail.preview_filename, old_preview)
        self.assertEqual(detail.filename_label.text(), "旧图.png")
        self.assertEqual(detail.editor.toPlainText(), "编辑框里不能丢的内容")
        self.assertTrue(detail.has_unsaved_changes())

    # ---------- 编辑信息与列表编辑 ----------

    def test_edit_info_from_detail_preserves_dirty_text_and_title_only_case(self) -> None:
        category_id = self.db.create_category("连衣裙")
        old_source = self._source("旧图.png", color=(160, 120, 90))
        prompt_id = self._add_prompt(
            category_id, "旧标题", old_source, prompt_text="数据库里的正文"
        )
        self.win.open_prompt(prompt_id)
        _events()
        detail = self.win.detail_view
        old_row = self.db.get_prompt(prompt_id)
        old_preview = old_row["preview_filename"]
        detail.editor.setPlainText("还没保存的新正文")
        _events()
        new_source = self._source("新图.png", color=(70, 160, 190))
        pending = import_image(new_source, self.previews)
        self.assertEqual(self._preview_files(), {old_preview, pending[0]})

        with patch(
            "ui.main_window.ask_for_prompt",
            return_value=PromptEditResult(title="新标题", new_image=pending),
        ) as ask:
            detail.edit_info_button.click()
            _events()
        self.assertEqual(ask.call_args.kwargs["mode"], "edit")
        self.assertEqual(ask.call_args.kwargs["initial_title"], "旧标题")
        self.assertEqual(ask.call_args.kwargs["current_preview"], old_preview)
        updated = self.db.get_prompt(prompt_id)
        self.assertEqual(updated["title"], "新标题")
        self.assertEqual(updated["preview_filename"], pending[0])
        self.assertEqual(updated["original_filename"], "新图.png")
        self.assertEqual(updated["original_path"], pending[1])
        self.assertEqual(updated["prompt_text"], "数据库里的正文")
        self.assertEqual(self._preview_files(), {pending[0]})
        self.assertFalse((self.previews / old_preview).exists())
        self.assertEqual(detail.title_label.text(), "新标题")
        self.assertEqual(
            _breadcrumb_texts(self.win), ["主目录", "/", "连衣裙", "/", "新标题"]
        )
        self.assertEqual(detail.preview_filename, pending[0])
        self.assertEqual(detail.filename_label.text(), "新图.png")
        self.assertEqual(detail.path_label.text(), pending[1])
        self.assertFalse(detail.image_display.pixmap().isNull())
        self.assertEqual(detail.editor.toPlainText(), "还没保存的新正文")
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(detail.status_label.text(), "● 未保存")

        detail.save_button.click()
        _events()
        saved = self.db.get_prompt(prompt_id)
        self.assertEqual(saved["prompt_text"], "还没保存的新正文")
        self.assertEqual(saved["title"], "新标题")
        self.assertEqual(saved["preview_filename"], pending[0])

        # 只改标题（new_image=None）：图片文件、预览字段和正在编辑的正文都不变。
        detail.editor.setPlainText("第二轮未保存文字")
        _events()
        with patch(
            "ui.main_window.ask_for_prompt",
            return_value=PromptEditResult(title="只改标题"),
        ):
            detail.edit_info_button.click()
            _events()
        title_only = self.db.get_prompt(prompt_id)
        self.assertEqual(title_only["title"], "只改标题")
        self.assertEqual(title_only["preview_filename"], pending[0])
        self.assertEqual(self._preview_files(), {pending[0]})
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "还没保存的新正文")
        self.assertEqual(detail.title_label.text(), "只改标题")
        self.assertEqual(detail.preview_filename, pending[0])
        self.assertEqual(detail.filename_label.text(), "新图.png")
        self.assertEqual(detail.editor.toPlainText(), "第二轮未保存文字")
        self.assertTrue(detail.has_unsaved_changes())

    def test_edit_info_db_failure_rolls_back_pending_and_keeps_old_and_dirty_text(self) -> None:
        category_id = self.db.create_category("连衣裙")
        old_source = self._source("旧图.png", color=(180, 140, 70))
        prompt_id = self._add_prompt(
            category_id, "旧标题", old_source, prompt_text="已保存正文"
        )
        self.win.open_prompt(prompt_id)
        _events()
        detail = self.win.detail_view
        old_row = self.db.get_prompt(prompt_id)
        old_preview = old_row["preview_filename"]
        detail.editor.setPlainText("编辑中且未保存")
        _events()
        new_source = self._source("失败新图.png", color=(50, 140, 200))
        pending = import_image(new_source, self.previews)
        self.assertEqual(self._preview_files(), {old_preview, pending[0]})

        with patch(
            "ui.main_window.ask_for_prompt",
            return_value=PromptEditResult(title="不应写入", new_image=pending),
        ), patch.object(
            self.db,
            "update_prompt_info",
            side_effect=sqlite3.OperationalError("写入失败"),
        ), patch("ui.main_window.show_warning") as warning:
            detail.edit_info_button.click()
            _events()
        warning.assert_called_once()
        self.assertEqual(warning.call_args.args[1], "修改失败")
        self.assertEqual(self.db.get_prompt(prompt_id), old_row)
        self.assertEqual(self._preview_files(), {old_preview})
        self.assertTrue((self.previews / old_preview).is_file())
        self.assertEqual(detail.title_label.text(), "旧标题")
        self.assertEqual(detail.preview_filename, old_preview)
        self.assertEqual(detail.filename_label.text(), "旧图.png")
        self.assertEqual(detail.editor.toPlainText(), "编辑中且未保存")
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(detail.status_label.text(), "● 未保存")

    def test_edit_from_subdirectory_uses_upgraded_dialog_and_replaces_image(self) -> None:
        category_id = self.db.create_category("连衣裙")
        old_source = self._source("旧图.png", color=(195, 125, 100))
        prompt_id = self._add_prompt(
            category_id, "列表旧标题", old_source, prompt_text="列表正文别动"
        )
        self.win.open_category(category_id)
        _events()
        old_row = self.db.get_prompt(prompt_id)
        old_preview = old_row["preview_filename"]
        self.assertFalse(self.win.sub_view.rows[0].thumbnail_label.pixmap().isNull())

        with patch(
            "ui.main_window.ask_for_prompt",
            return_value=PromptEditResult(title="列表新标题"),
        ) as ask:
            self.win.sub_view.rows[0].edit_button.click()
            _events()
        self.assertEqual(ask.call_args.kwargs["mode"], "edit")
        self.assertEqual(ask.call_args.kwargs["current_preview"], old_preview)
        title_only = self.db.get_prompt(prompt_id)
        self.assertEqual(title_only["title"], "列表新标题")
        self.assertEqual(title_only["preview_filename"], old_preview)
        self.assertEqual(title_only["prompt_text"], "列表正文别动")
        self.assertEqual(self._preview_files(), {old_preview})
        self.assertEqual(self.win.sub_view.rows[0].title_label.text(), "列表新标题")

        new_source = self._source("列表新图.png", color=(80, 180, 140))
        pending = import_image(new_source, self.previews)
        with patch(
            "ui.main_window.ask_for_prompt",
            return_value=PromptEditResult(title="新标题带新图", new_image=pending),
        ):
            self.win.sub_view.rows[0].edit_button.click()
            _events()
        updated = self.db.get_prompt(prompt_id)
        self.assertEqual(updated["title"], "新标题带新图")
        self.assertEqual(updated["preview_filename"], pending[0])
        self.assertEqual(updated["original_filename"], "列表新图.png")
        self.assertEqual(updated["original_path"], pending[1])
        self.assertEqual(updated["prompt_text"], "列表正文别动")
        self.assertEqual(self._preview_files(), {pending[0]})
        self.assertFalse((self.previews / old_preview).exists())
        self.assertEqual(self.win.sub_view.rows[0].title_label.text(), "新标题带新图")
        self.assertFalse(self.win.sub_view.rows[0].thumbnail_label.pixmap().isNull())

    # ---------- 删除清理与只读预览约束 ----------

    def test_delete_prompt_and_category_remove_their_preview_files(self) -> None:
        cat_a = self.db.create_category("连衣裙")
        cat_b = self.db.create_category("上衣")
        p1 = self._add_prompt(cat_a, "甲", self._source("甲.png", color=(180, 70, 70)))
        p2 = self._add_prompt(cat_a, "乙", self._source("乙.png", color=(70, 180, 70)))
        q1 = self._add_prompt(cat_b, "丙", self._source("丙.png", color=(70, 70, 180)))
        name1 = self.db.get_prompt(p1)["preview_filename"]
        name2 = self.db.get_prompt(p2)["preview_filename"]
        name3 = self.db.get_prompt(q1)["preview_filename"]
        self.assertEqual(self._preview_files(), {name1, name2, name3})

        self.win.open_category(cat_a)
        _events()
        with patch("ui.main_window.confirm_delete_prompt", return_value=True):
            self.win.sub_view.rows[0].delete_button.click()
            _events()
        self.assertIsNone(self.db.get_prompt(p1))
        self.assertEqual(self._preview_files(), {name2, name3})
        self.assertFalse((self.previews / name1).exists())
        self.assertTrue((self.previews / name2).is_file())
        self.assertEqual([row.prompt_id for row in self.win.sub_view.rows], [p2])

        self.assertTrue(self.win.go_home())
        _events()
        self.assertEqual(self.win.current_page, "home")
        target_row = next(
            row for row in self.win.home_view.rows if row.category_id == cat_a
        )
        with patch(
            "ui.main_window.ask_delete_category",
            return_value=DeleteCategoryDecision(action="delete"),
        ) as confirm:
            target_row.delete_button.click()
            _events()
        self.assertEqual(confirm.call_args.args[1:3], ("连衣裙", 1))
        self.assertIsNone(self.db.get_category(cat_a))
        self.assertEqual(self._preview_files(), {name3})
        self.assertFalse((self.previews / name2).exists())
        self.assertTrue((self.previews / name3).is_file())
        self.assertIsNotNone(self.db.get_prompt(q1))

    def test_ui_never_falls_back_to_original_path_when_preview_missing(self) -> None:
        category_id = self.db.create_category("连衣裙")
        decoy = self._source("只能作为原路径.png", color=(30, 180, 80))
        prompt_id = self.db.create_prompt(
            category_id,
            "只有原路径",
            "missing-preview.jpg",
            str(decoy.resolve()),
            decoy.name,
        )
        self.win.open_category(category_id)
        _events()
        row = self.win.sub_view.rows[0]
        self.assertEqual(row.thumbnail_label.text(), "预览缺失")
        self.assertTrue(row.thumbnail_label.pixmap().isNull())

        self.win.open_prompt(prompt_id)
        _events()
        detail = self.win.detail_view
        self.assertFalse(detail.has_preview)
        self.assertEqual(detail.placeholder_title.text(), "预览图文件缺失")
        self.assertIs(detail.image_stack.currentWidget(), detail.image_placeholder)
        self.assertTrue(detail.image_display.pixmap().isNull())
        self.assertTrue(detail.choose_image_button.isEnabled())

    def test_clicking_detail_image_opens_viewer_from_preview_path(self) -> None:
        category_id = self.db.create_category("连衣裙")
        source = self._source("封面.png", size=(400, 240), color=(120, 110, 190))
        prompt_id = self._add_prompt(category_id, "法式碎花", source)
        self.win.open_prompt(prompt_id)
        _events()
        detail = self.win.detail_view
        QTest.mouseClick(
            detail.image_display,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            detail.image_display.rect().center(),
        )
        _events()
        viewer = self.win._image_viewer
        self.assertIsNotNone(viewer)
        self.assertTrue(viewer.has_pixmap)
        self.assertEqual(
            viewer.source_path,
            preview_path(detail.preview_filename, self.previews),
        )
        self.assertTrue(viewer.isVisible())
        self.assertTrue(viewer.view.fit_mode)
        viewer.close_button.click()
        _events()
        self.assertFalse(viewer.isVisible())

        # 打开查看器不改变正文、脏状态或任何数据库字段。
        self.assertEqual(detail.editor.toPlainText(), "")
        self.assertFalse(detail.has_unsaved_changes())
        self.assertEqual(self.db.get_prompt(prompt_id)["preview_filename"], detail.preview_filename)


class ImageViewerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, self.root)
        self.previews = self.root / "data" / "previews"
        source = self.root / "big.png"
        image = Image.new("RGB", (1600, 800), (30, 80, 140))
        # 加一条明显的对角线区域，便于人眼检查平滑缩放方向。
        from PIL import ImageDraw

        ImageDraw.Draw(image).rectangle((500, 200, 1100, 600), fill=(230, 150, 60))
        image.save(source)
        filename, _, _ = import_image(source, self.previews)
        self.path = preview_path(filename, self.previews)
        self.viewer = ImageViewerDialog(self.path)
        self.addCleanup(self._dispose_viewer)
        self.viewer.resize(1000, 700)
        self.viewer.show()
        QTest.qWait(100)
        _events()
        self.view = self.viewer.view
        self.viewport = self.view.viewport()
        self.fit_zoom = self.view.zoom_factor

    def _dispose_viewer(self) -> None:
        self.viewer.close()
        self.viewer.deleteLater()
        _events()

    def test_viewer_is_dark_frameless_and_uses_smooth_graphics_view(self) -> None:
        self.assertTrue(
            bool(self.viewer.windowFlags() & Qt.WindowType.FramelessWindowHint)
        )
        self.assertIn("#101010", self.viewer.styleSheet())
        self.assertIn("QGraphicsView#imageGraphicsView", self.viewer.styleSheet())
        self.assertEqual(self.view.backgroundBrush().color().name(), "#101010")
        self.assertEqual(self.viewer.reset_button.text(), "适应窗口")
        self.assertEqual(self.viewer.close_button.text(), "关闭")
        self.assertIn("滚轮", self.viewer.hint_label.text())
        self.assertIn("左键", self.viewer.hint_label.text())
        self.assertIn("Esc", self.viewer.hint_label.text())
        self.assertEqual(
            self.view.dragMode(), self.view.DragMode.ScrollHandDrag
        )
        self.assertTrue(
            bool(
                self.view.renderHints()
                & QPainter.RenderHint.SmoothPixmapTransform
            )
        )
        self.assertEqual(
            self.view.pixmap_item().transformationMode(),
            Qt.TransformationMode.SmoothTransformation,
        )
        self.assertEqual((self.viewer.width(), self.viewer.height()), (1000, 700))

    def test_initial_fit_and_button_and_double_click_reset(self) -> None:
        self.assertTrue(self.view.fit_mode)
        self.assertGreater(self.fit_zoom, 0)
        self.assertAlmostEqual(
            self.view.transform().m11(), self.view.transform().m22()
        )
        shown = self.view.mapFromScene(
            self.view.pixmap_item().sceneBoundingRect()
        ).boundingRect()
        viewport_rect = self.viewport.rect()
        self.assertGreaterEqual(shown.left(), viewport_rect.left())
        self.assertGreaterEqual(shown.top(), viewport_rect.top())
        self.assertLessEqual(shown.right(), viewport_rect.right())
        self.assertLessEqual(shown.bottom(), viewport_rect.bottom())
        self.assertTrue(
            abs(shown.width() - viewport_rect.width()) <= 8
            or abs(shown.height() - viewport_rect.height()) <= 8
        )
        self.assertIn("适应窗口", self.viewer.zoom_label.text())

        center = QPointF(self.viewport.rect().center())
        self.view.zoom_at(1.8, center)
        _events()
        self.assertFalse(self.view.fit_mode)
        self.assertGreater(self.view.zoom_factor, self.fit_zoom * 1.7)
        self.assertIn("缩放", self.viewer.zoom_label.text())

        self.viewer.reset_button.click()
        _events()
        self.assertTrue(self.view.fit_mode)
        self.assertAlmostEqual(self.view.zoom_factor, self.fit_zoom, places=6)
        self.assertIn("适应窗口", self.viewer.zoom_label.text())

        self.view.zoom_at(1.7, center)
        _events()
        self.assertFalse(self.view.fit_mode)
        QTest.mouseDClick(
            self.viewport,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            self.viewport.rect().center(),
        )
        _events()
        self.assertTrue(self.view.fit_mode)
        self.assertAlmostEqual(self.view.zoom_factor, self.fit_zoom, places=6)

    def test_wheel_zoom_keeps_the_scene_point_under_cursor(self) -> None:
        # 直接从“适应窗口”状态，在图片内的偏心位置滚轮放大；即使某一方向
        # 此时仍小于视口，也不能把光标锚点钳回中心。
        pos = QPointF(
            self.viewport.width() * 0.68, self.viewport.height() * 0.42
        )
        before = self.view.mapToScene(pos.toPoint())
        self.assertTrue(0 < before.x() < 1600)
        self.assertTrue(0 < before.y() < 800)
        old_zoom = self.view.zoom_factor
        event = QWheelEvent(
            pos,
            QPointF(self.viewport.mapToGlobal(pos.toPoint())),
            QPoint(0, 0),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        self.view.wheelEvent(event)
        _events()
        after = self.view.mapToScene(pos.toPoint())
        self.assertFalse(self.view.fit_mode)
        self.assertAlmostEqual(self.view.zoom_factor, old_zoom * 1.18, places=4)
        self.assertLess(abs(after.x() - before.x()), 1.5)
        self.assertLess(abs(after.y() - before.y()), 1.5)

        zoomed = self.view.zoom_factor
        event_out = QWheelEvent(
            pos,
            QPointF(self.viewport.mapToGlobal(pos.toPoint())),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        self.view.wheelEvent(event_out)
        _events()
        self.assertAlmostEqual(self.view.zoom_factor, zoomed / 1.18, places=4)

    def test_left_drag_pans_after_zooming_in(self) -> None:
        self.view.zoom_at(2.4, QPointF(self.viewport.rect().center()))
        _events()
        h_before = self.view.horizontalScrollBar().value()
        v_before = self.view.verticalScrollBar().value()
        start = self.viewport.rect().center()
        end = start + QPoint(-80, -55)
        QTest.mousePress(
            self.viewport,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            start,
        )
        QTest.mouseMove(self.viewport, end, 50)
        QTest.mouseRelease(
            self.viewport,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            end,
        )
        _events()
        h_after = self.view.horizontalScrollBar().value()
        v_after = self.view.verticalScrollBar().value()
        self.assertNotEqual((h_after, v_after), (h_before, v_before))
        self.assertGreater(h_after, h_before)
        self.assertGreater(v_after, v_before)
        self.assertFalse(self.view.fit_mode)

    def test_close_button_and_escape_exit(self) -> None:
        self.viewer.close_button.click()
        _events()
        self.assertFalse(self.viewer.isVisible())

        second = ImageViewerDialog(self.path)
        self.addCleanup(second.deleteLater)
        second.resize(900, 650)
        second.show()
        QTest.qWait(80)
        _events()
        self.assertTrue(second.isVisible())
        # 焦点在图形视图里时，Esc 也必须能退出整个查看器。
        second.view.setFocus()
        QTest.keyClick(second.view, Qt.Key.Key_Escape)
        _events()
        self.assertFalse(second.isVisible())
        second.close()
        _events()


if __name__ == "__main__":
    unittest.main()
