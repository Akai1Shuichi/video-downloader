"""Video player that shows a subtitle line over the picture."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QRectF, QSizeF, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QResizeEvent, QTextOption
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
from PyQt6.QtMultimediaWidgets import QGraphicsVideoItem
from PyQt6.QtWidgets import (
    QGraphicsItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QSlider,
    QStyleOptionGraphicsItem,
    QVBoxLayout,
    QWidget,
)

from video_downloader.desktop.theme import TOKENS, icon
from video_downloader.desktop.widgets import button
from video_downloader.dubbing.models import Cover


def format_time(seconds: float) -> str:
    total = int(seconds)
    rest = f"{total // 60 % 60:02d}:{total % 60:02d}"
    return f"{total // 3600}:{rest}" if total >= 3600 else rest


class SubtitleItem(QGraphicsItem):
    """Yellow text with a dark outline near the bottom of the picture."""

    def __init__(self) -> None:
        super().__init__()
        self._area = QRectF()
        self._text = ""
        self._cover: Cover | None = None

    def set_area(self, area: QRectF) -> None:
        self.prepareGeometryChange()
        self._area = area

    def set_text(self, text: str) -> None:
        if text != self._text:
            self._text = text
            self.update()

    def set_cover(self, cover: Cover | None) -> None:
        """Hide this part of the picture and put the text there instead."""
        if cover != self._cover:
            self._cover = cover
            self.update()

    def boundingRect(self) -> QRectF:  # noqa: N802
        return self._area

    def paint(
        self,
        painter: QPainter | None,
        _option: QStyleOptionGraphicsItem | None,
        _widget: QWidget | None = None,
    ) -> None:
        if painter is None:
            return
        cover = None
        if self._cover:
            width, height = self._area.width(), self._area.height()
            cover = QRectF(
                self._area.left() + self._cover.left * width,
                self._area.top() + self._cover.top * height,
                (self._cover.right - self._cover.left) * width,
                (self._cover.bottom - self._cover.top) * height,
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(24, 26, 30, 232))
            painter.drawRoundedRect(cover, 4, 4)
        if not self._text:
            return
        size = max(12, round(min(self._area.width(), self._area.height()) * 0.055))
        font = QFont(painter.font())
        font.setPixelSize(size)
        font.setBold(True)
        painter.setFont(font)
        margin = self._area.width() * 0.06
        box = self._area.adjusted(margin, 0, -margin, -self._area.height() * 0.08)
        if cover:
            # One line sits in the middle of the cover; longer text grows upwards.
            box.setBottom(cover.center().y() + size * 0.75)
        option = QTextOption(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
        option.setWrapMode(QTextOption.WrapMode.WordWrap)
        painter.setPen(QPen(QColor("black")))
        for x, y in ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1)):
            painter.drawText(box.translated(x, y), self._text, option)
        painter.setPen(QPen(QColor(TOKENS["accent_text"])))
        painter.drawText(box, self._text, option)


class VideoPlayer(QWidget):
    position_changed = pyqtSignal(float)

    def __init__(self) -> None:
        super().__init__()
        self._path: Path | None = None
        self._scene = QGraphicsScene(self)
        self._scene.setBackgroundBrush(QBrush(QColor("black")))
        self._picture = QGraphicsVideoItem()
        self._subtitle = SubtitleItem()
        self._scene.addItem(self._picture)
        self._scene.addItem(self._subtitle)
        self._view = QGraphicsView(self._scene)
        self._view.setMinimumHeight(200)
        self._view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._audio = QAudioOutput(self)
        self._media = QMediaPlayer(self)
        self._media.setAudioOutput(self._audio)
        self._media.setVideoOutput(self._picture)
        self._media.durationChanged.connect(self._show_duration)
        self._media.positionChanged.connect(self._show_position)
        self._media.playbackStateChanged.connect(self._show_state)
        self._picture.nativeSizeChanged.connect(lambda _size: self._arrange())

        self._play = button("", "play", "btn_icon", "Phát")
        self._play.clicked.connect(self.toggle)
        self._seek = QSlider(Qt.Orientation.Horizontal)
        self._seek.setAccessibleName("Vị trí phát")
        self._seek.sliderMoved.connect(self._media.setPosition)
        self._time = QLabel("00:00 / 00:00")
        controls = QHBoxLayout()
        controls.addWidget(self._play)
        controls.addWidget(self._seek, 1)
        controls.addWidget(self._time)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._view, 1)
        layout.addLayout(controls)

    def load(self, path: Path | None, reload: bool = False) -> None:
        if path == self._path and not reload:
            return
        self._path = path
        self._media.stop()
        self._media.setSource(QUrl())
        if path is not None:
            self._media.setSource(QUrl.fromLocalFile(str(path.resolve())))
            # Pausing decodes the first frame, so the picture is not black.
            self._media.pause()

    def set_subtitle(self, text: str, cover: Cover | None = None) -> None:
        self._subtitle.set_text(text)
        self._subtitle.set_cover(cover)

    def toggle(self) -> None:
        if self._media.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._media.pause()
        else:
            self._media.play()

    def position(self) -> float:
        return self._media.position() / 1000

    def pause(self) -> None:
        self._media.pause()

    def play_from(self, seconds: float) -> None:
        self._media.setPosition(round(seconds * 1000) + 30)
        self._media.play()

    def resizeEvent(self, event: QResizeEvent | None) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._arrange()
        QTimer.singleShot(0, self._arrange)

    def _arrange(self) -> None:
        viewport = self._view.viewport()
        assert viewport is not None
        area = QRectF(viewport.rect())
        self._scene.setSceneRect(area)
        native = self._picture.nativeSize()
        size = native if native.isValid() else QSizeF(16, 9)
        size = size.scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio)
        self._picture.setSize(size)
        corner = (area.width() - size.width()) / 2, (area.height() - size.height()) / 2
        self._picture.setPos(*corner)
        self._subtitle.set_area(QRectF(*corner, size.width(), size.height()))

    def _show_duration(self, milliseconds: int) -> None:
        self._seek.setRange(0, milliseconds)
        self._show_position(self._media.position())

    def _show_position(self, milliseconds: int) -> None:
        if not self._seek.isSliderDown():
            self._seek.setValue(milliseconds)
        duration = format_time(self._media.duration() / 1000)
        self._time.setText(f"{format_time(milliseconds / 1000)} / {duration}")
        self.position_changed.emit(milliseconds / 1000)

    def _show_state(self, state: QMediaPlayer.PlaybackState) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self._play.setIcon(icon("pause" if playing else "play"))
        self._play.setToolTip("Tạm dừng" if playing else "Phát")
        self._play.setAccessibleName(self._play.toolTip())
