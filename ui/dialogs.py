"""本阶段用到的输入框、删除确认与未保存提醒。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from backup_utils import BackupSummary
from image_utils import (
    ImageImportError,
    delete_preview,
    get_previews_dir,
    import_image,
)
from .image_widgets import fit_pixmap, load_preview_pixmap
from .widgets import ElidedLabel, ThemedComboBox

IMAGE_FILE_FILTER = "图片文件 (*.png *.jpg *.jpeg *.webp *.bmp)"


class NameDialog(QDialog):
    """只收一个文本标题的小弹窗；空标题不会提交。"""

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        label: str,
        initial_text: str = "",
    ) -> None:
        super().__init__(parent)
        self._value = ""
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)

        self.prompt_label = QLabel(label)
        self.name_edit = QLineEdit(initial_text)
        self.name_edit.setClearButtonEnabled(True)
        self.name_edit.setMinimumHeight(34)
        self.name_edit.selectAll()

        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.hide()

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        self.ok_button.setText("确定")
        self.ok_button.setProperty("primary", True)
        self.cancel_button.setText("取消")
        self.ok_button.setDefault(True)
        self.cancel_button.setAutoDefault(False)

        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.name_edit.textChanged.connect(self._clear_error)

        layout.addWidget(self.prompt_label)
        layout.addWidget(self.name_edit)
        layout.addWidget(self.error_label)
        layout.addWidget(buttons)

        self.name_edit.setFocus()

    def _clear_error(self, _text: str) -> None:
        if self.error_label.isVisible():
            self.error_label.clear()
            self.error_label.hide()

    def accept(self) -> None:
        value = self.name_edit.text().strip()
        if not value:
            self.error_label.setText("名称不能为空，请填写后再确定。")
            self.error_label.show()
            self.name_edit.setFocus()
            return
        self._value = value
        super().accept()

    def value(self) -> str:
        return self._value


def ask_for_name(
    parent: QWidget | None,
    title: str,
    label: str,
    initial_text: str = "",
) -> str | None:
    dialog = NameDialog(parent, title, label, initial_text)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return dialog.value()
    return None


def _make_message_box(
    parent: QWidget | None,
    title: str,
    text: str,
    informative_text: str,
) -> QMessageBox:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    box.setInformativeText(informative_text)
    box.setModal(True)
    return box


@dataclass(frozen=True)
class DeleteCategoryDecision:
    action: Literal["delete", "migrate", "cancel"] = "cancel"
    target_category_id: int | None = None


class DeleteCategoryDialog(QDialog):
    """含次目录的主目录删除确认：彻底删除 / 选目标迁移后删除 / 取消。"""

    def __init__(
        self,
        parent: QWidget | None,
        category_name: str,
        subdirectory_count: int,
        other_categories: list[dict],
    ) -> None:
        super().__init__(parent)
        self._decision = DeleteCategoryDecision()
        self._other_categories = list(other_categories)
        self.setWindowTitle("删除主目录")
        self.setModal(True)
        self.setMinimumWidth(620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(11)

        self.banner_label = QLabel(f"当前包含 {subdirectory_count} 条次目录")
        self.banner_label.setObjectName("deleteCountBanner")
        self.banner_label.setStyleSheet(
            "QLabel { font-size: 17px; font-weight: 700; "
            "background-color: rgba(226, 164, 56, 38); "
            "border: 1px solid #d6a13a; border-radius: 6px; "
            "padding: 10px 12px; }"
        )
        self.banner_label.setWordWrap(True)
        layout.addWidget(self.banner_label)

        self.intro_label = QLabel(
            f"主目录「{category_name}」中还有次目录，请选择处理方式："
        )
        self.intro_label.setWordWrap(True)
        layout.addWidget(self.intro_label)

        self.delete_info_label = QLabel(
            "彻底删除会连同这些次目录、各自的提示词和关联预览图一起硬删除，无法恢复。"
        )
        self.delete_info_label.setWordWrap(True)
        layout.addWidget(self.delete_info_label)

        self.target_combo = ThemedComboBox()
        self.target_combo.setObjectName("migrationTargetCombo")
        self.target_combo.addItem(
            "请选择目标主目录…"
            if self._other_categories
            else "没有其他主目录可选",
            None,
        )
        for category in self._other_categories:
            self.target_combo.addItem(
                category["name"], int(category["id"])
            )
        self.target_combo.setEnabled(bool(self._other_categories))
        self.target_combo.currentIndexChanged.connect(
            self._update_migration_enabled
        )
        layout.addWidget(self.target_combo)

        self.migrate_hint_label = QLabel(
            "迁移只移动次目录、提示词和图片记录，不删除预览图；"
            "全部迁入目标后删除空的源主目录。"
        )
        self.migrate_hint_label.setWordWrap(True)
        layout.addWidget(self.migrate_hint_label)

        self.direct_delete_button = QPushButton(
            "连同次目录一起彻底删除（同步清理预览图）"
        )
        self.direct_delete_button.setObjectName("deleteCategoryDirectlyButton")
        self.migrate_button = QPushButton("迁移至其他主目录后删除")
        self.migrate_button.setObjectName("migrateThenDeleteButton")
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("cancelDeleteCategoryButton")
        for button in (
            self.direct_delete_button,
            self.migrate_button,
            self.cancel_button,
        ):
            button.setMinimumHeight(38)
        self.cancel_button.setMinimumWidth(100)

        self.direct_delete_button.clicked.connect(self._choose_direct_delete)
        self.migrate_button.clicked.connect(self._choose_migration)
        self.cancel_button.clicked.connect(self.reject)
        layout.addWidget(self.direct_delete_button)
        layout.addWidget(self.migrate_button)
        cancel_row = QHBoxLayout()
        cancel_row.addStretch(1)
        cancel_row.addWidget(self.cancel_button)
        layout.addLayout(cancel_row)
        self._update_migration_enabled()
        self.cancel_button.setDefault(True)

    def _update_migration_enabled(self, _index: int = -1) -> None:
        has_target = (
            self.target_combo.currentIndex() > 0
            and self.target_combo.currentData() is not None
        )
        self.migrate_button.setEnabled(has_target)
        if not self._other_categories:
            self.migrate_button.setToolTip("没有其他主目录可作为迁移目标")
        elif not has_target:
            self.migrate_button.setToolTip("请先在上方选择目标主目录")
        else:
            self.migrate_button.setToolTip("把全部次目录迁入所选主目录后删除当前空主目录")

    def _choose_direct_delete(self) -> None:
        self._decision = DeleteCategoryDecision(action="delete")
        self.accept()

    def _choose_migration(self) -> None:
        target_id = self.target_combo.currentData()
        if target_id is None:
            return
        self._decision = DeleteCategoryDecision(
            action="migrate", target_category_id=int(target_id)
        )
        self.accept()

    @property
    def decision(self) -> DeleteCategoryDecision:
        return self._decision


def build_empty_category_delete_box(
    parent: QWidget | None, category_name: str
) -> tuple[QMessageBox, QPushButton, QPushButton]:
    box = _make_message_box(
        parent,
        "删除主目录",
        f"确定要彻底删除主目录「{category_name}」吗？",
        "这个主目录里没有次目录。删除后无法恢复。",
    )
    delete_button = box.addButton(
        "彻底删除", QMessageBox.ButtonRole.DestructiveRole
    )
    cancel_button = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel_button)
    box.setEscapeButton(cancel_button)
    return box, delete_button, cancel_button


def ask_delete_category(
    parent: QWidget | None,
    category_name: str,
    subdirectory_count: int,
    other_categories: list[dict] | None = None,
) -> DeleteCategoryDecision:
    if subdirectory_count <= 0:
        box, delete_button, _cancel_button = build_empty_category_delete_box(
            parent, category_name
        )
        box.exec()
        if box.clickedButton() is delete_button:
            return DeleteCategoryDecision(action="delete")
        return DeleteCategoryDecision()
    dialog = DeleteCategoryDialog(
        parent,
        category_name,
        subdirectory_count,
        other_categories or [],
    )
    dialog.exec()
    return dialog.decision


def build_prompt_delete_box(
    parent: QWidget | None,
    title: str,
) -> tuple[QMessageBox, QPushButton, QPushButton]:
    text = f"确定要彻底删除次目录「{title}」吗？"
    informative = "它的提示词与关联预览图会一起被删除，删除后无法恢复。"
    box = _make_message_box(parent, "删除次目录", text, informative)
    delete_button = box.addButton("彻底删除", QMessageBox.ButtonRole.DestructiveRole)
    cancel_button = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel_button)
    box.setEscapeButton(cancel_button)
    return box, delete_button, cancel_button


def confirm_delete_prompt(parent: QWidget | None, title: str) -> bool:
    box, delete_button, _cancel_button = build_prompt_delete_box(parent, title)
    box.exec()
    return box.clickedButton() is delete_button


UnsavedAction = Literal["save", "discard", "cancel"]
BackupUnsavedAction = Literal["save", "skip", "cancel"]
RestoreUnsavedAction = Literal["save", "discard", "cancel"]


def build_restore_unsaved_box(
    parent: QWidget | None,
    title: str,
) -> tuple[QMessageBox, QPushButton, QPushButton, QPushButton]:
    text = "当前提示词有未保存的修改"
    informative = (
        f"「{title}」还有未保存的草稿。恢复备份会覆盖当前全部数据，"
        "是否先保存这份草稿（会一并写入覆盖前自动回滚备份）？"
    )
    box = _make_message_box(parent, "恢复前确认", text, informative)
    save_button = box.addButton(
        "保存当前并继续", QMessageBox.ButtonRole.AcceptRole
    )
    discard_button = box.addButton(
        "丢弃修改直接继续", QMessageBox.ButtonRole.DestructiveRole
    )
    cancel_button = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel_button)
    box.setEscapeButton(cancel_button)
    return box, save_button, discard_button, cancel_button


def ask_restore_unsaved_action(
    parent: QWidget | None, title: str
) -> RestoreUnsavedAction:
    box, save_button, discard_button, _cancel_button = build_restore_unsaved_box(
        parent, title
    )
    box.exec()
    clicked = box.clickedButton()
    if clicked is save_button:
        return "save"
    if clicked is discard_button:
        return "discard"
    return "cancel"


def build_restore_confirm_box(
    parent: QWidget | None,
    summary: BackupSummary,
) -> tuple[QMessageBox, QPushButton, QPushButton]:
    missing_note = (
        f"\n注意：有 {summary.missing_preview_count} 条记录引用的预览图未在备份包中找到。"
        if summary.missing_preview_count > 0
        else ""
    )
    text = "确认要从该备份包恢复数据吗？"
    informative = (
        f"备份文件：{summary.archive_path.name}\n"
        f"包含主目录：{summary.category_count} 个\n"
        f"包含提示词：{summary.prompt_count} 条\n"
        f"包含预览图：{summary.preview_count} 张\n"
        f"数据库大小：{summary.db_bytes / 1024:.1f} KB"
        f"{missing_note}\n\n"
        "恢复将覆盖当前全部提示词、预览图与偏好设置；"
        "覆盖前会自动将当前数据备份到程序同级 backups/ 目录，方便随时回退。"
    )
    box = _make_message_box(parent, "确认恢复备份", text, informative)
    confirm_button = box.addButton(
        "确认恢复备份", QMessageBox.ButtonRole.DestructiveRole
    )
    cancel_button = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
    # 破坏性操作默认焦点和 Esc 均落在取消，防止误按回车覆盖数据。
    box.setDefaultButton(cancel_button)
    box.setEscapeButton(cancel_button)
    return box, confirm_button, cancel_button


def confirm_restore_backup(
    parent: QWidget | None, summary: BackupSummary
) -> bool:
    box, confirm_button, _cancel_button = build_restore_confirm_box(
        parent, summary
    )
    box.exec()
    return box.clickedButton() is confirm_button


def build_backup_unsaved_box(
    parent: QWidget | None,
    title: str,
) -> tuple[QMessageBox, QPushButton, QPushButton, QPushButton]:
    text = "当前提示词有未保存的修改"
    informative = (
        f"「{title}」还有未保存的草稿。备份前要先保存吗？"
        "选择「直接备份已保存内容」不会包含这次尚未保存的改动。"
    )
    box = _make_message_box(parent, "备份前确认", text, informative)
    save_button = box.addButton("保存并备份", QMessageBox.ButtonRole.AcceptRole)
    skip_button = box.addButton(
        "直接备份已保存内容", QMessageBox.ButtonRole.DestructiveRole
    )
    cancel_button = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(save_button)
    box.setEscapeButton(cancel_button)
    return box, save_button, skip_button, cancel_button


def ask_backup_unsaved_action(
    parent: QWidget | None, title: str
) -> BackupUnsavedAction:
    box, save_button, skip_button, _cancel_button = build_backup_unsaved_box(
        parent, title
    )
    box.exec()
    clicked = box.clickedButton()
    if clicked is save_button:
        return "save"
    if clicked is skip_button:
        return "skip"
    return "cancel"


def build_unsaved_box(
    parent: QWidget | None,
    title: str,
) -> tuple[QMessageBox, QPushButton, QPushButton, QPushButton]:
    text = "当前提示词有未保存的修改"
    informative = (
        f"「{title}」还没有保存。离开前要先保存吗？"
        "选择「不保存直接离开」会丢掉这次修改。"
    )
    box = _make_message_box(parent, "未保存的修改", text, informative)
    save_button = box.addButton("保存并离开", QMessageBox.ButtonRole.AcceptRole)
    discard_button = box.addButton("不保存直接离开", QMessageBox.ButtonRole.DestructiveRole)
    cancel_button = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(save_button)
    box.setEscapeButton(cancel_button)
    return box, save_button, discard_button, cancel_button


def ask_unsaved_action(parent: QWidget | None, title: str) -> UnsavedAction:
    box, save_button, discard_button, _cancel_button = build_unsaved_box(parent, title)
    box.exec()
    clicked = box.clickedButton()
    if clicked is save_button:
        return "save"
    if clicked is discard_button:
        return "discard"
    return "cancel"


def show_warning(parent: QWidget | None, title: str, text: str) -> None:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    box.setModal(True)
    acknowledge = box.addButton("知道了", QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(acknowledge)
    box.setEscapeButton(acknowledge)
    box.exec()


def show_info(parent: QWidget | None, title: str, text: str) -> None:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Icon.Information)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    box.setModal(True)
    acknowledge = box.addButton("知道了", QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(acknowledge)
    box.setEscapeButton(acknowledge)
    box.exec()


@dataclass(frozen=True)
class PromptEditResult:
    """次目录弹窗结果；new_image 为 None 表示没有更换图片。"""

    title: str
    new_image: tuple[str, str, str] | None = None


class PromptEditDialog(QDialog):
    """新建或编辑次目录：标题 + 可选例图，取消时清理尚未入库的新预览。"""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        mode: Literal["create", "edit"] = "edit",
        previews_dir: str | Path | None = None,
        initial_title: str = "",
        current_preview: str = "",
        current_original_path: str = "",
        current_original_filename: str = "",
        initial_pending_image: tuple[str, str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        if mode not in ("create", "edit"):
            raise ValueError("mode 只能是 create 或 edit")

        self._mode = mode
        self._previews_dir = (
            Path(previews_dir) if previews_dir is not None else get_previews_dir()
        )
        self._current_preview = current_preview or ""
        self._current_original_path = current_original_path or ""
        self._current_original_filename = current_original_filename or ""
        self._pending_image: tuple[str, str, str] | None = initial_pending_image
        self._result: PromptEditResult | None = None

        self.setWindowTitle("新建次目录" if mode == "create" else "编辑次目录")
        self.setModal(True)
        self.setMinimumWidth(500)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)

        layout.addWidget(QLabel("次目录标题："))
        self.title_edit = QLineEdit(initial_title)
        self.title_edit.setClearButtonEnabled(True)
        self.title_edit.setMinimumHeight(34)
        self.title_edit.selectAll()
        layout.addWidget(self.title_edit)

        self.title_error = QLabel("")
        self.title_error.setWordWrap(True)
        self.title_error.hide()
        layout.addWidget(self.title_error)

        layout.addSpacing(4)
        layout.addWidget(
            QLabel("例图（可不选）：" if mode == "create" else "例图：")
        )

        self.preview_label = QLabel()
        self.preview_label.setObjectName("promptDialogPreview")
        self.preview_label.setFixedSize(300, 190)
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setWordWrap(True)
        self.preview_label.setFrameShape(QFrame.Shape.StyledPanel)
        self.preview_label.setAutoFillBackground(True)
        preview_palette = self.preview_label.palette()
        preview_palette.setColor(
            QPalette.ColorRole.Window,
            preview_palette.color(QPalette.ColorRole.AlternateBase),
        )
        self.preview_label.setPalette(preview_palette)

        self.filename_label = ElidedLabel("")
        self.filename_label.setObjectName("promptDialogFilename")
        self.filename_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.filename_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        self.image_hint = QLabel("")
        self.image_hint.setObjectName("promptDialogImageHint")
        self.image_hint.setWordWrap(True)
        self.image_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint_font = self.image_hint.font()
        hint_font.setPointSizeF(9.5)
        self.image_hint.setFont(hint_font)

        self.choose_button = QPushButton("选择图片")
        self.choose_button.setMinimumHeight(34)
        self.choose_button.setMinimumWidth(120)
        self.choose_button.clicked.connect(self._choose_image)

        image_actions = QHBoxLayout()
        image_actions.addStretch(1)
        image_actions.addWidget(self.choose_button)
        image_actions.addStretch(1)

        layout.addWidget(
            self.preview_label, 0, Qt.AlignmentFlag.AlignHCenter
        )
        layout.addWidget(self.filename_label)
        layout.addWidget(self.image_hint)
        layout.addLayout(image_actions)
        layout.addSpacing(6)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        self.ok_button.setText("保存")
        self.ok_button.setProperty("primary", True)
        self.cancel_button.setText("取消")
        self.ok_button.setDefault(True)
        self.cancel_button.setAutoDefault(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.title_edit.textChanged.connect(self._clear_title_error)
        self._refresh_preview()
        self.title_edit.setFocus()

    def _clear_title_error(self, _text: str) -> None:
        if not self.title_error.isHidden():
            self.title_error.clear()
            self.title_error.hide()

    def _choose_image(self) -> None:
        selected, _selected_filter = QFileDialog.getOpenFileName(
            self, "选择图片", "", IMAGE_FILE_FILTER
        )
        if not selected:
            return
        try:
            new_image = import_image(selected, self._previews_dir)
        except ImageImportError as exc:
            show_warning(self, "图片无法使用", str(exc))
            return

        previous_pending = self._pending_image
        self._pending_image = new_image
        if previous_pending is not None and previous_pending[0] != new_image[0]:
            delete_preview(previous_pending[0], self._previews_dir)
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        if self._pending_image is not None:
            preview_filename, _path, original_filename = self._pending_image
            self._show_preview(
                preview_filename,
                original_filename,
                pending=True,
            )
        else:
            self._show_preview(
                self._current_preview,
                self._current_original_filename,
                pending=False,
            )

    def _show_preview(
        self,
        preview_filename: str,
        original_filename: str,
        *,
        pending: bool,
    ) -> None:
        pixmap = load_preview_pixmap(preview_filename, self._previews_dir)
        if pixmap is not None:
            self.preview_label.setPixmap(
                fit_pixmap(
                    pixmap,
                    self.preview_label.size(),
                    self.preview_label.devicePixelRatioF(),
                )
            )
            display_name = original_filename or preview_filename
            self.filename_label.setText(display_name)
            self.filename_label.setToolTip(display_name)
            self.image_hint.setText(
                "已选择新图片，点击「保存」后生效。"
                if pending
                else "当前例图；点击「选择图片」可以更换。"
            )
            return

        self.preview_label.clear()
        if preview_filename:
            self.preview_label.setText("预览图文件缺失\n请重新选择图片")
            display_name = original_filename or preview_filename
            self.filename_label.setText(display_name)
            self.filename_label.setToolTip(display_name)
            self.image_hint.setText("当前预览文件不可用，直接保存不会改动原有图片记录。")
        else:
            self.preview_label.setText("未配图")
            self.filename_label.setText("未配图")
            self.filename_label.setToolTip("")
            self.image_hint.setText("不选图片也可以保存，稍后可在详情页补图。")

    def _discard_pending(self) -> None:
        if self._pending_image is not None:
            delete_preview(self._pending_image[0], self._previews_dir)
            self._pending_image = None

    def accept(self) -> None:
        value = self.title_edit.text().strip()
        if not value:
            self.title_error.setText("次目录标题不能为空，请填写后再保存。")
            self.title_error.show()
            self.title_edit.setFocus()
            return
        self._result = PromptEditResult(
            title=value,
            new_image=self._pending_image,
        )
        # 新预览的所有权交给调用方：数据库成功后再决定保留或清理。
        self._pending_image = None
        super().accept()

    def done(self, result: int) -> None:
        if int(result) != int(QDialog.DialogCode.Accepted):
            self._discard_pending()
        super().done(result)

    @property
    def result_data(self) -> PromptEditResult | None:
        return self._result


def ask_for_prompt(
    parent: QWidget | None,
    *,
    mode: Literal["create", "edit"],
    previews_dir: str | Path | None = None,
    initial_title: str = "",
    current_preview: str = "",
    current_original_path: str = "",
    current_original_filename: str = "",
    initial_pending_image: tuple[str, str, str] | None = None,
) -> PromptEditResult | None:
    dialog = PromptEditDialog(
        parent,
        mode=mode,
        previews_dir=previews_dir,
        initial_title=initial_title,
        current_preview=current_preview,
        current_original_path=current_original_path,
        current_original_filename=current_original_filename,
        initial_pending_image=initial_pending_image,
    )
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return dialog.result_data
    return None


class MovePromptDialog(QDialog):
    """搬家目标选择：只展示调用方传入的其他主目录，必须选定才能确认。"""

    def __init__(
        self,
        parent: QWidget | None,
        prompt_title: str,
        target_categories: list[dict],
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("搬家")
        self.setModal(True)
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(11)

        self.intro_label = QLabel(f"将「{prompt_title}」搬移到：")
        self.intro_label.setWordWrap(True)
        layout.addWidget(self.intro_label)

        self.target_list = QListWidget()
        self.target_list.setObjectName("moveTargetList")
        self.target_list.setMinimumHeight(170)
        self.target_list.setSpacing(2)
        for category in target_categories:
            item = QListWidgetItem(category["name"])
            item.setSizeHint(QSize(0, 40))
            item.setData(Qt.ItemDataRole.UserRole, int(category["id"]))
            self.target_list.addItem(item)
        self.target_list.setCurrentRow(-1)
        layout.addWidget(self.target_list)

        self.hint_label = QLabel(
            "搬家会保留原有的置顶状态，并追加到目标主目录对应分区的末尾。"
        )
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        self.ok_button.setText("确认搬家")
        self.ok_button.setProperty("primary", True)
        self.cancel_button.setText("取消")
        self.ok_button.setEnabled(False)
        self.cancel_button.setDefault(True)
        self.cancel_button.setAutoDefault(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.target_list.currentRowChanged.connect(self._update_ok_enabled)
        self.target_list.itemDoubleClicked.connect(self._accept_item)
        layout.addWidget(buttons)

    def _update_ok_enabled(self, _row: int = -1) -> None:
        self.ok_button.setEnabled(self.selected_category_id is not None)

    def _accept_item(self, _item: QListWidgetItem) -> None:
        if self.selected_category_id is not None:
            self.accept()

    @property
    def selected_category_id(self) -> int | None:
        item = self.target_list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        return int(value) if value is not None else None


def ask_move_target(
    parent: QWidget | None,
    prompt_title: str,
    target_categories: list[dict],
) -> int | None:
    if not target_categories:
        return None
    dialog = MovePromptDialog(parent, prompt_title, target_categories)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return dialog.selected_category_id
    return None
