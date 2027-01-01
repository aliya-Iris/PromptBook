"""PromptBook 日间 / 夜间主题：调色板 + 完整 QSS。"""

from __future__ import annotations

from dataclasses import dataclass
from string import Template

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

DEFAULT_THEME = "dark"
VALID_THEMES = ("dark", "light")
THEME_NAMES = {"dark": "夜间 · 炭灰", "light": "日间 · 暖纸"}


@dataclass(frozen=True)
class ThemeSpec:
    bg: str
    surface: str
    panel: str
    panel_hover: str
    input_bg: str
    editor_bg: str
    border: str
    border_strong: str
    text: str
    muted: str
    subtle: str
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_text: str
    accent_soft: str
    danger: str
    danger_bg: str
    warning: str
    selection_bg: str
    selection_text: str
    button_bg: str
    button_hover: str
    button_pressed: str
    disabled_bg: str
    disabled_text: str
    scrollbar: str
    scrollbar_hover: str
    pin_text: str
    pin_bg: str
    pin_border: str
    tooltip_bg: str
    tooltip_text: str
    midlight: str
    mid: str
    dark: str
    light: str
    shadow: str


THEMES: dict[str, ThemeSpec] = {
    "dark": ThemeSpec(
        bg="#1B1E20",
        surface="#22262A",
        panel="#282D31",
        panel_hover="#30363B",
        input_bg="#1F2326",
        editor_bg="#202428",
        border="#394248",
        border_strong="#4A555D",
        text="#E8E4DB",
        muted="#B0ACA2",
        subtle="#848C8F",
        accent="#79B8B0",
        accent_hover="#91CBC3",
        accent_pressed="#65A69E",
        accent_text="#11211F",
        accent_soft="rgba(121, 184, 176, 36)",
        danger="#E3938A",
        danger_bg="rgba(227, 147, 138, 28)",
        warning="#E7C17C",
        selection_bg="#426B66",
        selection_text="#F7F4EC",
        button_bg="#2D3338",
        button_hover="#374046",
        button_pressed="#24292D",
        disabled_bg="#252A2D",
        disabled_text="#788082",
        scrollbar="#47535A",
        scrollbar_hover="#66767E",
        pin_text="#EDD08B",
        pin_bg="rgba(237, 208, 139, 28)",
        pin_border="rgba(237, 208, 139, 95)",
        tooltip_bg="#30373C",
        tooltip_text="#F1EEE6",
        midlight="#374247",
        mid="#59656C",
        dark="#111416",
        light="#4A555B",
        shadow="#0E1011",
    ),
    "light": ThemeSpec(
        bg="#F3EDE3",
        surface="#FAF6EE",
        panel="#FCF8F0",
        panel_hover="#FFFDF8",
        input_bg="#FFFDF9",
        editor_bg="#FFFDF9",
        border="#D9CEBE",
        border_strong="#BCAE9B",
        text="#2F2A24",
        muted="#6D655B",
        subtle="#978D80",
        accent="#2C7568",
        accent_hover="#25675C",
        accent_pressed="#1E5A50",
        accent_text="#FFFFFF",
        accent_soft="rgba(44, 117, 104, 30)",
        danger="#B5473E",
        danger_bg="rgba(181, 71, 62, 24)",
        warning="#94621A",
        selection_bg="#2F7C6E",
        selection_text="#FFFFFF",
        button_bg="#F4EDE1",
        button_hover="#ECE2D2",
        button_pressed="#E2D6C3",
        disabled_bg="#EBE4D8",
        disabled_text="#8B8173",
        scrollbar="#CABEAE",
        scrollbar_hover="#A89A86",
        pin_text="#80560F",
        pin_bg="rgba(196, 133, 38, 26)",
        pin_border="rgba(165, 107, 25, 95)",
        tooltip_bg="#2F2A24",
        tooltip_text="#FFFDF8",
        midlight="#E9DFD0",
        mid="#B5A792",
        dark="#AFA08A",
        light="#FFFDF8",
        shadow="#D2C6B4",
    ),
}

_QSS_TEMPLATE = Template(
    """
/* ---------- 基础文字与窗口 ---------- */
QWidget { color: $text; }
QMainWindow, QDialog { background-color: $bg; }
QToolTip {
    background-color: $tooltip_bg;
    color: $tooltip_text;
    border: 1px solid $border_strong;
    border-radius: 5px;
    padding: 5px 8px;
}
QLabel { background: transparent; }
QLabel:disabled { color: $subtle; }
QLabel#pageSubtitle, QLabel#searchSummary, QLabel#subdirectoryCount,
QLabel#promptOriginalFilename, QLabel#searchCategoryName,
QLabel#searchOriginalFilename, QLabel#saveHint, QLabel#originalPath,
QLabel#promptDialogImageHint, QLabel#searchEmptySection {
    color: $muted;
}
QLabel#searchEmptySection { padding: 8px 16px; }

/* ---------- 空状态 ---------- */
QLabel#homeEmptyState, QLabel#subEmptyState, QLabel#searchEmptyState {
    color: $muted;
    background-color: $panel;
    border: 1px dashed $border_strong;
    border-radius: 14px;
    padding: 36px 28px;
    font-size: 12pt;
}

/* ---------- 卡片 / 列表行 ---------- */
QFrame#categoryRow, QFrame#promptRow, QFrame#promptCard,
QFrame#searchCategoryRow, QFrame#searchPromptRow {
    background-color: $panel;
    border: 1px solid $border;
    border-radius: 10px;
}
QFrame#categoryRow:hover, QFrame#promptRow:hover, QFrame#promptCard:hover,
QFrame#searchCategoryRow:hover, QFrame#searchPromptRow:hover {
    background-color: $panel_hover;
    border-color: $border_strong;
}
QFrame#promptThumbnail, QFrame#searchThumbnail, QLabel#promptThumbnail,
QLabel#searchThumbnail {
    background-color: $input_bg;
    border: 1px solid $border;
    border-radius: 8px;
    color: $muted;
}
QLabel#pinBadge {
    color: $pin_text;
    background-color: $pin_bg;
    border: 1px solid $pin_border;
    border-radius: 9px;
    padding: 2px 8px;
    font-weight: 600;
}

/* ---------- 按钮 ---------- */
QPushButton {
    background-color: $button_bg;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 7px;
    padding: 6px 13px;
    min-height: 20px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: $button_hover;
    border-color: $accent;
}
QPushButton:pressed { background-color: $button_pressed; }
QPushButton:focus { border-color: $accent; }
QPushButton:checked {
    background-color: $accent;
    color: $accent_text;
    border-color: $accent;
    font-weight: 700;
}
QPushButton:checked:hover { background-color: $accent_hover; }
QPushButton:disabled {
    background-color: $disabled_bg;
    color: $disabled_text;
    border-color: $border;
}
QPushButton#homeNewButton, QPushButton#subNewButton,
QPushButton[primary="true"] {
    background-color: $accent;
    color: $accent_text;
    border-color: $accent;
    font-weight: 700;
}
QPushButton#homeNewButton:hover, QPushButton#subNewButton:hover,
QPushButton[primary="true"]:hover { background-color: $accent_hover; }
QPushButton#homeNewButton:pressed, QPushButton#subNewButton:pressed,
QPushButton[primary="true"]:pressed { background-color: $accent_pressed; }
QPushButton#homeNewButton:disabled, QPushButton#subNewButton:disabled,
QPushButton[primary="true"]:disabled {
    background-color: $disabled_bg;
    color: $disabled_text;
    border-color: $border;
}
QPushButton#breadcrumbLink {
    background: transparent;
    border: none;
    color: $accent;
    padding: 4px 6px;
    font-weight: 600;
}
QPushButton#breadcrumbLink:hover {
    background-color: $accent_soft;
    border-radius: 6px;
}
QPushButton#themeToggleButton {
    background-color: $accent_soft;
    color: $accent;
    border: 1px solid $accent;
    border-radius: 16px;
    padding: 5px 12px;
    font-weight: 700;
}
QPushButton#themeToggleButton:hover {
    background-color: $accent;
    color: $accent_text;
}
QPushButton#copyPromptButton {
    background-color: $button_bg;
    color: $accent;
    border: 1px solid $accent;
    padding: 5px 11px;
    font-weight: 600;
}
QPushButton#copyPromptButton:hover { background-color: $accent_soft; }
QPushButton#copyPromptButton[copied="true"] {
    background-color: $accent;
    color: $accent_text;
    border-color: $accent;
}
QPushButton#copyFilenameButton, QPushButton#locateOriginalButton {
    background-color: $button_bg;
    color: $muted;
    border: 1px solid $border_strong;
    border-radius: 6px;
    padding: 3px 10px;
    min-height: 18px;
    font-size: 9pt;
    font-weight: 500;
}
QPushButton#copyFilenameButton:hover, QPushButton#locateOriginalButton:hover {
    color: $text;
    background-color: $button_hover;
    border-color: $accent;
}
QPushButton#copyFilenameButton[copied="true"] {
    background-color: $accent;
    color: $accent_text;
    border-color: $accent;
    font-weight: 600;
}
QPushButton#copyFilenameButton:disabled, QPushButton#locateOriginalButton:disabled {
    background-color: $disabled_bg;
    color: $disabled_text;
    border-color: $border;
}
QPushButton#backupButton, QPushButton#detailPrevButton, QPushButton#detailNextButton {
    background-color: $button_bg;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 7px;
    padding: 4px 11px;
    min-height: 20px;
    font-weight: 500;
}
QPushButton#backupButton:hover, QPushButton#detailPrevButton:hover, QPushButton#detailNextButton:hover {
    background-color: $button_hover;
    border-color: $accent;
}
QPushButton#backupButton:disabled, QPushButton#detailPrevButton:disabled, QPushButton#detailNextButton:disabled {
    background-color: $disabled_bg;
    color: $disabled_text;
    border-color: $border;
}
QPushButton#backupButton::menu-indicator {
    image: none;
    width: 0px;
}
QLabel#detailPositionLabel {
    color: $muted;
    font-size: 9.5pt;
    font-weight: 600;
}
QPushButton#saveButton:disabled {
    background-color: $disabled_bg;
    color: $disabled_text;
    border-color: $border;
}
QPushButton#saveButton[dirty="true"] {
    background-color: $accent;
    color: $accent_text;
    border-color: $accent;
    font-weight: 700;
}
QPushButton#saveButton[dirty="true"]:hover { background-color: $accent_hover; }
QPushButton#saveButton[dirty="true"]:pressed { background-color: $accent_pressed; }
QPushButton#deleteCategoryDirectlyButton {
    color: $danger;
    background-color: $danger_bg;
    border-color: $danger;
}
QPushButton#deleteCategoryDirectlyButton:hover { background-color: $danger_bg; border-color: $danger; }
QPushButton#migrateThenDeleteButton { color: $warning; border-color: $border_strong; }

/* ---------- 输入框 / 记事本 ---------- */
QLineEdit, QTextEdit, QComboBox, QListWidget {
    background-color: $input_bg;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 8px;
    selection-background-color: $selection_bg;
    selection-color: $selection_text;
}
QLineEdit { padding: 6px 10px; min-height: 22px; }
QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QListWidget:focus {
    border: 1px solid $accent;
}
QLineEdit:disabled, QTextEdit:disabled, QComboBox:disabled, QListWidget:disabled {
    background-color: $disabled_bg;
    color: $disabled_text;
    border-color: $border;
}
QLineEdit#globalSearchEdit { padding: 6px 30px 6px 12px; border-radius: 10px; }
QTextEdit#promptEditor {
    background-color: $editor_bg;
    border: 1px solid $border_strong;
    border-radius: 10px;
    padding: 10px 12px;
}
QTextEdit#promptEditor:focus { border: 1px solid $accent; }
QComboBox { padding: 6px 10px; min-height: 22px; }
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 28px;
    border: none;
    background-color: transparent;
}
QComboBox QAbstractItemView {
    background-color: $surface;
    color: $text;
    border: 1px solid $border_strong;
    selection-background-color: $accent;
    selection-color: $accent_text;
    outline: 0;
}
QListWidget { padding: 4px; outline: 0; }
QListWidget::item { padding: 8px 10px; border-radius: 6px; }
QListWidget::item:hover { background-color: $panel_hover; }
QListWidget::item:selected {
    background-color: $accent;
    color: $accent_text;
}
QMenu {
    background-color: $surface;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 8px;
    padding: 6px;
}
QMenu::item { padding: 7px 24px 7px 12px; border-radius: 5px; }
QMenu::item:selected { background-color: $accent; color: $accent_text; }
QMenu::item:disabled { color: $disabled_text; }
QMenu::separator { height: 1px; background: $border; margin: 5px 8px; }

/* ---------- 详情页图片区与状态 ---------- */
QLabel#detailImage {
    background-color: $panel;
    border: 1px solid $border;
    border-radius: 10px;
}
QFrame#imagePlaceholder {
    background-color: $panel;
    border: 1px solid $border;
    border-radius: 10px;
}
QFrame#imageDropZone {
    background: transparent;
    border: none;
    border-radius: 10px;
}
QFrame#imageDropZone[dropActive="true"] {
    background-color: $accent_soft;
    border: 2px dashed $accent;
    border-radius: 12px;
}
QScrollArea#subScrollArea[dropActive="true"] {
    background-color: $accent_soft;
    border: 2px dashed $accent;
    border-radius: 12px;
}
QLabel#originalFilename { color: $text; font-weight: 700; }
QLabel#saveStatus { color: $muted; font-weight: 600; }
QLabel#saveStatus[dirty="true"] { color: $warning; }
QLabel#promptDialogPreview {
    background-color: $panel;
    border: 1px solid $border;
    border-radius: 8px;
    color: $muted;
}
QLabel#promptDialogFilename { color: $text; }

/* ---------- 滚动区域 / 滚动条 / 分隔条 ---------- */
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QAbstractScrollArea::corner { background: transparent; }
QScrollBar:vertical { background: transparent; width: 11px; margin: 2px; }
QScrollBar::handle:vertical {
    background-color: $scrollbar;
    min-height: 32px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover { background-color: $scrollbar_hover; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
    background: transparent;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 11px; margin: 2px; }
QScrollBar::handle:horizontal {
    background-color: $scrollbar;
    min-width: 32px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover { background-color: $scrollbar_hover; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
    background: transparent;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QSplitter::handle { background: transparent; }
QSplitter::handle:hover { background-color: $accent_soft; border-radius: 3px; }

/* ---------- 状态栏 / 消息框 ---------- */
QStatusBar {
    background-color: $surface;
    color: $text;
    border-top: 1px solid $border;
    padding: 3px 10px;
}
QStatusBar::item { border: none; }
QMessageBox { background-color: $bg; }
QMessageBox QLabel { color: $text; }
QMessageBox QLabel#qt_msgbox_informativelabel { color: $muted; }
"""
)


def normalize_theme(value: str | None) -> str:
    return value if value in VALID_THEMES else DEFAULT_THEME


def theme_spec(theme: str) -> ThemeSpec:
    return THEMES[normalize_theme(theme)]


def build_stylesheet(theme: str) -> str:
    spec = theme_spec(theme)
    return _QSS_TEMPLATE.substitute(spec.__dict__)


def build_palette(theme: str) -> QPalette:
    spec = theme_spec(theme)
    palette = QPalette()
    role = QPalette.ColorRole
    group = QPalette.ColorGroup
    palette.setColor(role.Window, QColor(spec.bg))
    palette.setColor(role.WindowText, QColor(spec.text))
    palette.setColor(role.Base, QColor(spec.input_bg))
    palette.setColor(role.AlternateBase, QColor(spec.panel))
    palette.setColor(role.ToolTipBase, QColor(spec.tooltip_bg))
    palette.setColor(role.ToolTipText, QColor(spec.tooltip_text))
    palette.setColor(role.Text, QColor(spec.text))
    palette.setColor(role.Button, QColor(spec.button_bg))
    palette.setColor(role.ButtonText, QColor(spec.text))
    palette.setColor(role.BrightText, QColor(spec.accent_text))
    palette.setColor(role.Light, QColor(spec.light))
    palette.setColor(role.Midlight, QColor(spec.midlight))
    palette.setColor(role.Mid, QColor(spec.mid))
    palette.setColor(role.Dark, QColor(spec.dark))
    palette.setColor(role.Shadow, QColor(spec.shadow))
    palette.setColor(role.Highlight, QColor(spec.accent))
    palette.setColor(role.HighlightedText, QColor(spec.accent_text))
    palette.setColor(role.Link, QColor(spec.accent))
    palette.setColor(role.LinkVisited, QColor(spec.accent))
    palette.setColor(role.PlaceholderText, QColor(spec.muted))
    for disabled_role in (
        role.WindowText,
        role.Text,
        role.ButtonText,
        role.ToolTipText,
    ):
        palette.setColor(group.Disabled, disabled_role, QColor(spec.disabled_text))
    palette.setColor(group.Disabled, role.Base, QColor(spec.disabled_bg))
    palette.setColor(group.Disabled, role.Button, QColor(spec.disabled_bg))
    palette.setColor(group.Disabled, role.Highlight, QColor(spec.scrollbar))
    palette.setColor(group.Disabled, role.HighlightedText, QColor(spec.disabled_text))
    return palette


def apply_theme(app: QApplication, theme: str | None) -> str:
    """即时应用主题，返回规范化后的主题名。"""
    normalized = normalize_theme(theme)
    app.setStyle("Fusion")
    app.setPalette(build_palette(normalized))
    app.setStyleSheet(build_stylesheet(normalized))
    return normalized


def theme_toggle_text(current_theme: str) -> str:
    """按钮显示的是点击后将切换到的目标模式。"""
    return "☀ 日间" if normalize_theme(current_theme) == "dark" else "☾ 夜间"
