"""Dark theme with a deep yellow accent: tokens, style sheet, and icons.

Shapes and layers follow the Editor Video AI app, so both tools feel related: the title bar and
navigation lie on ``bg_base``, pages on ``bg_layer``, and groups on ``bg_card``. Every color is a
token; change it here to change the whole app.
"""

from __future__ import annotations

from pathlib import Path
from string import Template

from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QApplication

# Solid colors: Qt style sheets do not blend transparent ones reliably on every widget.
TOKENS = {
    # Layers, from the frame of the window to the areas that look sunken
    "bg_base": "#17140d",
    "bg_layer": "#110f09",
    "bg_card": "#1c1911",
    "bg_card_hover": "#242015",
    "bg_flyout": "#1f1b12",
    "bg_input": "#1a1710",
    "bg_input_focus": "#0e0c07",
    "bg_smoke": "#0c0a06",
    # Lines
    "stroke_card": "#332d1e",
    "stroke_control": "#3d3624",
    "stroke_control_bottom": "#2c2719",
    "stroke_strong": "#6b6045",
    "divider": "#2a2518",
    # Controls
    "fill_control": "#252015",
    "fill_control_hover": "#2f291b",
    "fill_control_pressed": "#1f1b12",
    "fill_control_disabled": "#1a1710",
    "fill_subtle_hover": "#262116",
    "fill_subtle_pressed": "#201c12",
    "fill_selected": "#33290f",
    # Text
    "text_primary": "#f6f2e7",
    "text_secondary": "#bbb19b",
    "text_tertiary": "#8f8570",
    "text_disabled": "#665d49",
    "text_on_accent": "#1a1400",
    # Accent: fills use the deep yellow, thin lines and links a lighter one
    "accent": "#cf9200",
    "accent_hover": "#dfa00a",
    "accent_pressed": "#b07b00",
    "accent_line": "#e8ae1c",
    "accent_text": "#f3c14b",
    "accent_disabled": "#2b2413",
    "selection": "#7a5700",
    # States; warnings are orange so that they differ from the accent
    "critical": "#f87171",
    "critical_bg": "#2e1917",
    "critical_bg_hover": "#3c1f1c",
    "critical_stroke": "#5e2a26",
    "success": "#34d399",
    "success_bg": "#10251c",
    "success_stroke": "#1d493b",
    "caution": "#fb923c",
    "caution_bg": "#2c1c0f",
    "caution_stroke": "#754318",
    # Shapes and type
    "radius_control": "4px",
    "radius_card": "8px",
    "font_body": "14px",
    "font_caption": "12px",
    "font_large": "18px",
    "font_subtitle": "20px",
    "font_title": "28px",
}
# The Chinese fonts are named so that every system uses its usual one for the original lines.
FAMILIES = [
    "Segoe UI Variable Text", "Segoe UI", "Inter", "Noto Sans",
    "Microsoft YaHei UI", "Noto Sans CJK SC", "sans-serif",
]
_IMAGES = Path(__file__).parent

_ICONS = {
    "download": "M10 3v10m0 0 4-4m-4 4-4-4M4 16.5h12",
    "subtitles": "M3.5 4.5h13v11h-13zM6 9.5h3m2.5 0H14M6 12.5h5m2.5 0h.5",
    "settings": "M3 6h7m4 0h3M3 14h3m4 0h7M12 4.2a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6zM8 12.2"
    "a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6z",
    "folder": "M3 15.5v-11h5l1.7 2H17v9z",
    "menu": "M3 5.5h14M3 10h14M3 14.5h14",
    "back": "M16 10H4m0 0 5-5m-5 5 5 5",
    "play": "M6.5 4v12l9.5-6z",
    "pause": "M7 4.5v11M13 4.5v11",
    "close": "m5 5 10 10M15 5 5 15",
    "retry": "M15.5 7A6.2 6.2 0 1 0 16 11.5M16 3.5V7.4h-3.9",
    "paste": "M7 4.5H4.5v12h11v-12H13M7 3h6v3H7z",
    "video": "M3 5h10v10H3zM13 9l4-2.5v7L13 11",
    "voice": "M10 3a2 2 0 0 0-2 2v5a2 2 0 0 0 4 0V5a2 2 0 0 0-2-2zM5.5 9.5a4.5 4.5 0 0 0 9 0M10 14"
    "v3",
    "volume": "M3.5 8v4h3l3.5 3V5L6.5 8zM13 7.5a3.5 3.5 0 0 1 0 5M15 5.5a6.3 6.3 0 0 1 0 9",
    "hide": "M3 10s2.5-4.5 7-4.5S17 10 17 10s-2.500 4.500-7 4.500S3 10 3 10zM4.500 16 15.500 4",
    "text": "M4 5h12M10 5v11M7 16h6",
    "clock": "M10 3.500a6.500 6.500 0 1 0 0 13 6.500 6.500 0 0 0 0-13zM10 6v4.200l2.700 1.600",
    "key": "M12.500 3.500a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM9.700 10.300 3.500 16.500h3V14.500h2v-2",
    "auto": "M11 3 5 11.500h4.500L9 17l6-8.500h-4.500z",
}


def icon(name: str, color: str = TOKENS["text_primary"], size: int = 20) -> QIcon:
    """Draw a line icon, with a dimmed version for disabled controls."""
    result = QIcon()
    result.addPixmap(_draw(name, color, size), QIcon.Mode.Normal)
    result.addPixmap(_draw(name, TOKENS["text_disabled"], size), QIcon.Mode.Disabled)
    return result


def _draw(name: str, color: str, size: int) -> QPixmap:
    fill = color if name in {"play", "auto"} else "none"
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20">'
        f'<path d="{_ICONS[name]}" fill="{fill}" stroke="{color}" stroke-width="1.3" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    # Twice the size, to stay sharp on dense screens.
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(0, 0, size * 2, size * 2))
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return pixmap


_STYLE = Template("""
* { color: $text_primary; font-size: $font_body; outline: none; }
QMainWindow, QDialog, QMessageBox { background-color: $bg_layer; }
QToolTip {
    background-color: $bg_flyout; color: $text_primary; border: 1px solid $stroke_card;
    padding: 6px 8px; font-size: $font_caption;
}
#window_root, #title_bar, #sidebar { background-color: $bg_base; }
#content_container {
    background-color: $bg_layer; border-top: 1px solid $stroke_card;
    border-left: 1px solid $stroke_card; border-top-left-radius: $radius_card;
}
QStackedWidget, QSplitter, #page_body, QScrollArea { background: transparent; border: none; }

/* Text */
QLabel { background: transparent; }
#app_title { font-weight: 600; }
#page_heading { font-size: $font_title; font-weight: 600; }
#subtitle { font-size: $font_large; font-weight: 600; }
#section_heading { font-weight: 600; }
#secondary { color: $text_secondary; }
#caption { color: $text_secondary; font-size: $font_caption; }
#error_text { color: $critical; }
#success_text { color: $success; }

/* Navigation */
#nav_btn {
    text-align: left; min-height: 36px; margin: 1px 6px; padding: 0 12px; border: none;
    border-left: 3px solid transparent; border-radius: $radius_control;
    background-color: transparent;
}
#nav_btn:hover { background-color: $fill_subtle_hover; }
#nav_btn:pressed { background-color: $fill_subtle_pressed; color: $text_secondary; }
#nav_btn:checked {
    background-color: $fill_selected; border-left: 3px solid $accent_line; font-weight: 600;
}
#nav_btn:focus { background-color: $fill_control_hover; }
#service_chip {
    background-color: $bg_card; border: 1px solid $stroke_card; border-radius: $radius_control;
    padding: 5px 10px; font-size: $font_caption; color: $text_secondary;
}
#service_chip[state="ok"] {
    background-color: $success_bg; border-color: $success_stroke; color: $success;
    font-weight: 600;
}

/* Groups */
#card {
    background-color: $bg_card; border: 1px solid $stroke_card; border-radius: $radius_card;
}
#drop_area {
    background-color: $bg_smoke; border: 1px dashed $stroke_strong; border-radius: $radius_card;
}
#drop_area:hover { border-color: $accent_line; }
#drop_area[active="true"] { border: 1px solid $accent_line; background-color: $fill_selected; }
#thumbnail { background-color: $bg_smoke; border-radius: $radius_control; }
#info_bar { border-radius: $radius_card; border: 1px solid $stroke_card; }
#info_bar[kind="error"] { background-color: $critical_bg; border-color: $critical_stroke; }
#info_bar[kind="warning"] { background-color: $caution_bg; border-color: $caution_stroke; }

/* Buttons: one primary button for each visible area */
QPushButton {
    background-color: $fill_control; border: 1px solid $stroke_control;
    border-bottom-color: $stroke_control_bottom; border-radius: $radius_control;
    padding: 6px 14px;
}
QPushButton:hover { background-color: $fill_control_hover; }
QPushButton:pressed { background-color: $fill_control_pressed; color: $text_secondary; }
QPushButton:focus { border-color: $accent_line; }
QPushButton:disabled {
    background-color: $fill_control_disabled; border-color: $stroke_control_bottom;
    color: $text_disabled;
}
QPushButton#btn_primary {
    background-color: $accent; border: 1px solid $accent; color: $text_on_accent;
    font-weight: 600;
}
QPushButton#btn_primary:hover { background-color: $accent_hover; border-color: $accent_hover; }
QPushButton#btn_primary:pressed { background-color: $accent_pressed; }
QPushButton#btn_primary:focus { border-color: $text_primary; }
QPushButton#btn_primary:disabled {
    background-color: $accent_disabled; border-color: $accent_disabled; color: $text_disabled;
}
QPushButton#btn_danger { color: $critical; }
QPushButton#btn_danger:hover {
    background-color: $critical_bg; border-color: $critical_stroke;
}
QPushButton#btn_danger:pressed { background-color: $critical_bg_hover; }
QPushButton#btn_danger:disabled { color: $text_disabled; }
QPushButton#btn_subtle { background-color: transparent; border-color: transparent; }
QPushButton#btn_subtle:hover { background-color: $fill_subtle_hover; }
QPushButton#btn_subtle:pressed { background-color: $fill_subtle_pressed; }
QPushButton#btn_subtle:focus { border-color: $accent_line; }
QPushButton#btn_icon {
    background-color: transparent; border-color: transparent; padding: 6px;
}
QPushButton#btn_icon:hover { background-color: $fill_subtle_hover; }
QPushButton#btn_icon:focus { border-color: $accent_line; }
QPushButton::menu-indicator { image: none; width: 0; }

/* Input */
QLineEdit, QPlainTextEdit {
    background-color: $bg_input; border: 1px solid $stroke_control;
    border-bottom: 1px solid $stroke_strong; border-radius: $radius_control; padding: 6px 10px;
    selection-background-color: $selection; selection-color: #ffffff;
}
QLineEdit:hover { background-color: $fill_control_hover; }
QLineEdit:focus, QPlainTextEdit:focus {
    background-color: $bg_input_focus; border-bottom: 2px solid $accent_line;
}
QLineEdit:disabled { background-color: $fill_control_disabled; color: $text_disabled; }
QComboBox {
    background-color: $fill_control; border: 1px solid $stroke_control;
    border-bottom-color: $stroke_control_bottom; border-radius: $radius_control;
    padding: 5px 10px; min-height: 22px;
}
QComboBox:hover { background-color: $fill_control_hover; }
QComboBox:focus { border-color: $accent_line; }
QComboBox:disabled { background-color: $fill_control_disabled; color: $text_disabled; }
QComboBox::drop-down { border: none; width: 28px; }
QComboBox::down-arrow { image: url($images/chevron.svg); width: 12px; height: 12px; }
QComboBox QAbstractItemView {
    background-color: $bg_flyout; border: 1px solid $stroke_card; padding: 4px;
    selection-background-color: $fill_selected; selection-color: $text_primary;
}
QComboBox QAbstractItemView::item {
    min-height: 32px; padding: 0 10px; border-radius: $radius_control;
}
QMenu {
    background-color: $bg_flyout; border: 1px solid $stroke_card; padding: 4px;
}
QMenu::item { padding: 7px 28px 7px 12px; border-radius: $radius_control; }
QMenu::item:selected { background-color: $fill_selected; }
QMenu::item:disabled { color: $text_disabled; }

/* Progress and sliders */
QProgressBar {
    background-color: $stroke_control; border: none; border-radius: 2px; max-height: 4px;
}
QProgressBar::chunk { background-color: $accent; border-radius: 2px; }
QSlider { min-height: 22px; }
QSlider::groove:horizontal { height: 4px; background: $stroke_strong; border-radius: 2px; }
QSlider::sub-page:horizontal { background: $accent; border-radius: 2px; }
QSlider::sub-page:horizontal:disabled { background: $stroke_strong; }
QSlider::handle:horizontal {
    background: $accent_line; border: 5px solid $fill_control_hover; width: 10px; height: 10px;
    margin: -8px 0; border-radius: 10px;
}
QSlider::handle:horizontal:hover, QSlider::handle:horizontal:focus { background: $text_primary; }
QSlider::handle:horizontal:disabled { background: $text_disabled; }

/* Table and scroll bars */
QTableWidget {
    background-color: $bg_card; border: 1px solid $stroke_card; border-radius: $radius_card;
    gridline-color: transparent;
}
QHeaderView { background-color: transparent; }
QHeaderView::section {
    background-color: $bg_card; color: $text_secondary; font-size: $font_caption;
    font-weight: 600; padding: 8px 10px; border: none; border-bottom: 1px solid $divider;
}
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical {
    background: $stroke_control; min-height: 24px; border-radius: 2px;
}
QScrollBar::handle:vertical:hover { background: $stroke_strong; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSplitter::handle { background: transparent; }
QGraphicsView {
    background-color: #000000; border: 1px solid $stroke_card; border-radius: $radius_card;
}
""")


def apply_theme(app: QApplication) -> None:
    """Use the Fusion style, which looks the same on every system, with these colors."""
    font = QFont()
    font.setFamilies(FAMILIES)
    font.setPixelSize(14)
    app.setStyle("Fusion")
    app.setFont(font)
    roles = QPalette.ColorRole
    palette = QPalette()
    for role, token in (
        (roles.Window, "bg_layer"), (roles.WindowText, "text_primary"),
        (roles.Base, "bg_input"), (roles.AlternateBase, "bg_card"),
        (roles.ToolTipBase, "bg_flyout"), (roles.ToolTipText, "text_primary"),
        (roles.Text, "text_primary"), (roles.Button, "fill_control"),
        (roles.ButtonText, "text_primary"), (roles.Highlight, "selection"),
        (roles.HighlightedText, "text_primary"), (roles.Link, "accent_text"),
        (roles.PlaceholderText, "text_tertiary"),
    ):
        palette.setColor(role, QColor(TOKENS[token]))
    for role in (roles.WindowText, roles.Text, roles.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(TOKENS["text_disabled"]))
    app.setPalette(palette)
    app.setStyleSheet(_STYLE.substitute(TOKENS, images=_IMAGES.as_posix()))
