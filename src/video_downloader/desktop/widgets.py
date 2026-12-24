"""Controls and small helpers shared by the pages."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import (
    QObject,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    pyqtProperty,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QImage,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QResizeEvent,
)
from PyQt6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from video_downloader.desktop.theme import TOKENS, icon

ERRORS = {
    "INVALID_URL": "Link không hợp lệ. Kiểm tra lại link vừa dán.",
    "UNSUPPORTED_SITE": "Trang này chưa được hỗ trợ.",
    "VIDEO_UNAVAILABLE": "Video đã bị xóa, để riêng tư hoặc bị chặn xem.",
    "LOGIN_REQUIRED": "Video cần đăng nhập nên không tải được. Thử một video công khai.",
    "RATE_LIMITED": "Trang đang giới hạn lượt tải. Đợi vài phút rồi thử lại.",
    "NETWORK_ERROR": "Không tải được. Kiểm tra mạng rồi thử lại.",
    "FFMPEG_MISSING": "Máy chưa có FFmpeg. Cài FFmpeg rồi thử lại.",
    "POSTPROCESS_ERROR": "File tải về bị lỗi. Thử lại hoặc chọn chất lượng khác.",
    "WRITE_ERROR": "Không ghi được file. Kiểm tra thư mục lưu và chỗ trống trên ổ đĩa.",
    "DUBBING_ERROR": "Chưa làm xong. Bấm chạy lại, phần đã làm được giữ nguyên.",
}


def explain(error: dict[str, str]) -> str:
    return ERRORS.get(error["code"], "Có lỗi ngoài dự kiến. Thử lại.")


def label(text: str = "", name: str = "", wrap: bool = False) -> QLabel:
    result = QLabel(text)
    result.setObjectName(name)
    result.setWordWrap(wrap)
    # Titles come from web pages and may contain characters that look like markup.
    result.setTextFormat(Qt.TextFormat.PlainText)
    return result


def button(
    text: str = "", icon_name: str = "", name: str = "", tip: str = ""
) -> QPushButton:
    result = QPushButton(text)
    result.setObjectName(name)
    # Only the keyboard shows the focus frame.
    result.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    if icon_name:
        color = TOKENS["text_on_accent" if name == "btn_primary" else "text_primary"]
        result.setIcon(icon(icon_name, color))
        result.setIconSize(QSize(18, 18))
    if tip:
        result.setToolTip(tip)
        result.setAccessibleName(tip)
    return result


class ElidedLabel(QLabel):
    """One line that ends in "…" when it does not fit; the full text is in the tooltip."""

    def __init__(self, text: str = "", name: str = "") -> None:
        super().__init__()
        self._full = ""
        self.setObjectName(name)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.set_full_text(text)

    def set_full_text(self, text: str) -> None:
        self._full = " ".join(text.split())
        self.setToolTip(self._full)
        self._elide()

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, event: QResizeEvent | None) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        mode = Qt.TextElideMode.ElideRight
        self.setText(self.fontMetrics().elidedText(self._full, mode, max(0, self.width() - 2)))


class ToggleSwitch(QAbstractButton):
    def __init__(self, checked: bool = False, name: str = "") -> None:
        super().__init__()
        self._position = float(checked)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setAccessibleName(name)
        self.setFixedSize(40, 22)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._slide = QPropertyAnimation(self, b"position", self)
        self._slide.setDuration(120)
        self.toggled.connect(self._animate)

    def _get_position(self) -> float:
        return self._position

    def _set_position(self, value: float) -> None:
        self._position = value
        self.update()

    position = pyqtProperty(float, _get_position, _set_position)

    def _animate(self, checked: bool) -> None:
        style = self.style()
        hint = QStyle.StyleHint.SH_Widget_Animation_Duration
        if not self.isVisible() or (style and style.styleHint(hint, None, self) == 0):
            self._set_position(float(checked))
            return
        self._slide.stop()
        self._slide.setEndValue(float(checked))
        self._slide.start()

    def keyPressEvent(self, event: QKeyEvent | None) -> None:  # noqa: N802
        if event and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event: QPaintEvent | None) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        on, enabled = self.isChecked(), self.isEnabled()
        hover = enabled and self.underMouse()
        track = QRectF(1.5, 1.5, 37, 19)
        if on:
            fill = "accent_disabled" if not enabled else "accent_hover" if hover else "accent"
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(TOKENS[fill]))
        else:
            line = TOKENS["text_secondary" if enabled else "text_disabled"]
            painter.setPen(QPen(QColor(line)))
            painter.setBrush(QColor(TOKENS["fill_control_hover" if hover else "bg_input_focus"]))
        painter.drawRoundedRect(track, 9.5, 9.5)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(TOKENS["text_primary"])))
            painter.drawRoundedRect(track.adjusted(-1, -1, 1, 1), 10.5, 10.5)
        knob = "text_disabled" if not enabled else "text_on_accent" if on else "text_secondary"
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(TOKENS[knob]))
        radius = 6 if hover else 5
        painter.drawEllipse(QPointF(11 + 19 * self._position, 11), radius, radius)


class Card(QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("card")


class SettingCard(Card):
    """Icon and title on the left, the control on the right, the explanation in a tooltip."""

    def __init__(self, icon_name: str, title: str, tip: str, control: QWidget) -> None:
        super().__init__()
        picture = QLabel()
        picture.setPixmap(icon(icon_name).pixmap(20, 20))
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(label(title))
        self.detail = label("", "caption", wrap=True)
        self.detail.hide()
        self.setToolTip(tip)
        texts.addWidget(self.detail)
        if not control.accessibleName():
            control.setAccessibleName(title)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 12, 16, 12)
        row.setSpacing(16)
        row.addWidget(picture)
        row.addLayout(texts, 1)
        row.addWidget(control)

    def set_detail(self, text: str) -> None:
        """Show a value that can change, such as a folder, below the title."""
        self.detail.setText(text)
        self.detail.setVisible(bool(text))


class InfoBar(QFrame):
    """Message above the page content, with an optional action."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("info_bar")
        self._text = label("", wrap=True)
        self._action = button()
        self._callback: Callable[[], None] | None = None
        self._action.clicked.connect(lambda: self._callback and self._callback())
        close = button("", "close", "btn_icon", "Đóng thông báo")
        close.clicked.connect(self.hide)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 7, 7, 7)
        row.addWidget(self._text, 1)
        row.addWidget(self._action)
        row.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        self.hide()

    def text(self) -> str:
        return self._text.text()

    def show_message(
        self,
        text: str,
        kind: str = "error",
        action: str = "",
        callback: Callable[[], None] | None = None,
    ) -> None:
        self._text.setText(text)
        self._action.setText(action)
        self._action.setVisible(bool(action))
        self._callback = callback
        set_property(self, "kind", kind)
        self.setVisible(bool(text))


class Thumbnail(QLabel):
    """Picture cropped to fill a fixed rounded rectangle."""

    def __init__(self, width: int, height: int) -> None:
        super().__init__()
        self.setObjectName("thumbnail")
        self.setFixedSize(width, height)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clear_picture()

    def clear_picture(self) -> None:
        self.setPixmap(icon("video", TOKENS["text_tertiary"], 24).pixmap(24, 24))

    def set_picture(self, data: bytes) -> None:
        image = QImage.fromData(data)
        if image.isNull():
            return
        size = self.size() * 2
        fill = Qt.AspectRatioMode.KeepAspectRatioByExpanding
        scaled = image.scaled(size, fill, Qt.TransformationMode.SmoothTransformation)
        result = QPixmap(size)
        result.fill(Qt.GlobalColor.transparent)
        painter = QPainter(result)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(0, 0, size.width(), size.height()), 8, 8)
        painter.setClipPath(shape)
        painter.drawImage(
            (size.width() - scaled.width()) // 2, (size.height() - scaled.height()) // 2, scaled
        )
        painter.end()
        result.setDevicePixelRatio(2)
        self.setPixmap(result)


class Page(QWidget):
    """Title and scrolling content, as wide as is comfortable to read."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.info = InfoBar()
        body = QWidget()
        body.setObjectName("page_body")
        self.content = QVBoxLayout(body)
        self.content.setContentsMargins(24, 0, 24, 24)
        self.content.setSpacing(8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        top = QVBoxLayout()
        top.setContentsMargins(24, 20, 24, 12)
        top.setSpacing(12)
        top.addWidget(label(title, "page_heading"))
        top.addWidget(self.info)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(top)
        layout.addWidget(scroll, 1)


def set_property(widget: QWidget, name: str, value: object) -> None:
    """Change a property used in the style sheet and restyle the widget."""
    widget.setProperty(name, value)
    _restyle(widget)


def set_name(widget: QWidget, name: str) -> None:
    """Change which style sheet rule applies to a widget."""
    if widget.objectName() != name:
        widget.setObjectName(name)
        _restyle(widget)


def _restyle(widget: QWidget) -> None:
    if style := widget.style():
        style.unpolish(widget)
        style.polish(widget)


class _TaskSignals(QObject):
    finished = pyqtSignal(object)
    failed = pyqtSignal(str)


class _Task(QRunnable):
    def __init__(self, work: Callable[[], Any]) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._work = work
        self.signals = _TaskSignals()

    def run(self) -> None:
        signal, value = self.signals.finished, None
        try:
            value = self._work()
        except Exception as exc:
            signal, value = self.signals.failed, str(exc)
        try:
            signal.emit(value)
        except RuntimeError:
            pass  # The app was closed while this was running.


_running: set[_Task] = set()


def run_in_background(
    work: Callable[[], Any],
    finished: Callable[[Any], None],
    failed: Callable[[str], None] = lambda _message: None,
) -> None:
    """Run a slow call outside the window's thread; the callbacks run inside it."""
    task = _Task(work)
    _running.add(task)
    task.signals.finished.connect(finished)
    task.signals.failed.connect(failed)
    for signal in (task.signals.finished, task.signals.failed):
        signal.connect(lambda _value, done=task: _running.discard(done))
    pool = QThreadPool.globalInstance()
    assert pool is not None
    pool.start(task)


def format_number(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def format_size(size: float) -> str:
    if size >= 1e9:
        return f"{size / 1e9:.1f} GB".replace(".", ",")
    return f"{size / 1e6:.1f} MB".replace(".", ",")
