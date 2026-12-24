"""Page for downloading videos from links."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QSettings, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QGuiApplication
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QProgressBar,
    QVBoxLayout,
)

from video_downloader.desktop.downloads import ACTIVE_STATES, Download, DownloadManager
from video_downloader.desktop.player import format_time
from video_downloader.desktop.widgets import (
    Card,
    ElidedLabel,
    Page,
    Thumbnail,
    button,
    explain,
    format_size,
    label,
    set_name,
)
from video_downloader.errors import InvalidUrlError
from video_downloader.models import Quality
from video_downloader.url_utils import extract_links

QUALITIES: tuple[tuple[str, Quality], ...] = (
    ("Tốt nhất", "best"),
    ("1080p", "1080"),
    ("720p", "720"),
    ("480p", "480"),
)
PLATFORMS = {
    "facebook": "Facebook",
    "instagram": "Instagram",
    "tiktok": "TikTok",
    "douyin": "Douyin",
    "other": "Trang khác",
}


class DownloadCard(Card):
    dub_requested = pyqtSignal(Path)
    remove_requested = pyqtSignal(object)

    def __init__(self, item: Download, manager: DownloadManager) -> None:
        super().__init__()
        self.item = item
        self._manager = manager
        self._seen: tuple[object, ...] = ()
        self._has_picture = False
        self.picture = Thumbnail(104, 66)
        self.name = ElidedLabel(name="section_heading")
        self.details = ElidedLabel(name="secondary")
        self.status = ElidedLabel(name="secondary")
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)

        self.stop = button("Dừng", name="btn_danger")
        self.stop.clicked.connect(self._cancel)
        self.again = button("Thử lại", "retry")
        self.again.clicked.connect(lambda: manager.retry(item))
        self.dub = button("Làm vietsub", "subtitles")
        self.dub.clicked.connect(lambda: item.path and self.dub_requested.emit(item.path))
        self.play = button("", "play", "btn_icon", "Mở video")
        self.play.clicked.connect(lambda: item.path and open_path(item.path))
        self.show_folder = button("", "folder", "btn_icon", "Mở thư mục chứa video")
        self.show_folder.clicked.connect(lambda: open_path(item.folder))
        self.forget = button("", "close", "btn_icon", "Bỏ khỏi danh sách (file vẫn còn)")
        self.forget.clicked.connect(lambda: self.remove_requested.emit(item))

        texts = QVBoxLayout()
        texts.setSpacing(3)
        for widget in (self.name, self.details, self.status, self.progress):
            texts.addWidget(widget)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 12, 10)
        row.setSpacing(14)
        row.addWidget(self.picture)
        row.addLayout(texts, 1)
        actions = QHBoxLayout()
        actions.setSpacing(4)
        for widget in (
            self.stop, self.again, self.dub, self.play, self.show_folder, self.forget,
        ):
            actions.addWidget(widget)
        row.addLayout(actions)
        self.refresh()

    def refresh(self) -> None:
        item = self.item
        # Read the state once and first; the download changes it from another thread.
        state = item.state
        active = state in ACTIVE_STATES
        seen = (
            state, item.title, item.duration, item.percent, item.speed, item.eta,
            item.size, item.cancel, item.thumbnail is None,
        )
        if seen == self._seen:
            return
        self._seen = seen
        if item.thumbnail and not self._has_picture:
            self.picture.set_picture(item.thumbnail)
            self._has_picture = True
        self.name.set_full_text(item.title or item.url)
        facts = [PLATFORMS[item.platform]]
        if item.uploader and item.uploader != "unknown":
            facts.append(item.uploader)
        if item.duration:
            facts.append(format_time(item.duration))
        if item.resolution:
            facts.append(f"{item.resolution}p")
        if item.size:
            facts.append(format_size(item.size))
        self.details.set_full_text(", ".join(facts))
        names = {"error": "error_text", "done": "success_text"}
        set_name(self.status, names.get(state, "secondary"))
        self.status.set_full_text(self._status_text(state))
        if item.error:
            self.status.setToolTip(item.error["detail"][:500])

        done = state == "done"
        self.progress.setVisible(active)
        unknown = item.percent is None or state in {"reading", "finishing"}
        self.progress.setRange(0, 0 if unknown and state != "queued" else 100)
        self.progress.setValue(round(item.percent or 0))
        self.stop.setVisible(active)
        self.stop.setEnabled(not item.cancel)
        self.again.setVisible(state in {"error", "cancelled"})
        for widget in (self.dub, self.play, self.show_folder):
            widget.setVisible(done)
        self.forget.setVisible(not active)

    def _status_text(self, state: str) -> str:
        item = self.item
        if item.cancel and state in ACTIVE_STATES:
            return "Đang dừng"
        if state == "downloading":
            parts = [f"Đang tải {item.percent:.0f}%" if item.percent is not None else "Đang tải"]
            if item.speed:
                parts.append(f"{format_size(item.speed)}/s")
            if item.eta:
                parts.append(f"còn {format_time(item.eta)}")
            return ", ".join(parts)
        if state == "error" and item.error:
            return explain(item.error)
        return {
            "queued": "Đang chờ tới lượt",
            "reading": "Đang tìm video",
            "finishing": "Đang hoàn tất file",
            "done": "Đã tải xong",
            "cancelled": "Đã dừng. Bấm Thử lại để tải tiếp.",
        }.get(state, "")

    def _cancel(self) -> None:
        self._manager.cancel(self.item)
        self.refresh()


class DownloadPage(Page):
    dub_requested = pyqtSignal(Path)
    folder_requested = pyqtSignal()

    def __init__(self, manager: DownloadManager, folder: Path, preferences: QSettings) -> None:
        super().__init__("Tải video")
        self._manager = manager
        self._folder = folder
        self._preferences = preferences
        self._cards: dict[str, DownloadCard] = {}

        self.link = QLineEdit()
        self.link.setPlaceholderText("Dán link TikTok, Douyin, Facebook hoặc Instagram")
        self.link.setAccessibleName("Link video")
        self.link.setToolTip("Dán được nhiều link, hoặc cả đoạn chia sẻ chép từ app khác")
        self.link.setClearButtonEnabled(True)
        self.link.setMinimumHeight(38)
        self.link.returnPressed.connect(self.download)
        paste = button("Dán", "paste")
        paste.setMinimumHeight(38)
        paste.clicked.connect(self._paste)
        self.start = button("Tải xuống", "download", "btn_primary")
        self.start.setMinimumHeight(38)
        self.start.clicked.connect(self.download)
        entry = QHBoxLayout()
        entry.addWidget(self.link, 1)
        entry.addWidget(paste)
        entry.addWidget(self.start)

        self.quality = QComboBox()
        self.quality.setAccessibleName("Chất lượng")
        for text, value in QUALITIES:
            self.quality.addItem(text, value)
        saved = self.quality.findData(preferences.value("quality", "best"))
        self.quality.setCurrentIndex(max(0, saved))
        self.quality.currentIndexChanged.connect(
            lambda _index: preferences.setValue("quality", self.quality.currentData())
        )
        self.folder_label = ElidedLabel(str(folder), "secondary")
        change = button("Đổi thư mục", "folder", "btn_subtle")
        change.clicked.connect(self.folder_requested)
        options = QHBoxLayout()
        options.setSpacing(8)
        options.addWidget(label("Chất lượng"))
        options.addWidget(self.quality)
        options.addSpacing(16)
        options.addWidget(label("Lưu vào"))
        options.addWidget(self.folder_label, 1)
        options.addWidget(change)

        card = Card()
        box = QVBoxLayout(card)
        box.setContentsMargins(16, 16, 16, 12)
        box.setSpacing(12)
        box.addLayout(entry)
        box.addLayout(options)
        self.content.addWidget(card)

        self.list_title = label("Danh sách tải", "section_heading")
        self.clear = button("Xóa mục đã xong", name="btn_subtle")
        self.clear.clicked.connect(self._clear_finished)
        row = QHBoxLayout()
        row.setContentsMargins(0, 14, 0, 0)
        row.addWidget(self.list_title, 1)
        row.addWidget(self.clear)
        self.content.addLayout(row)
        self.empty = label(
            "Chưa có video nào. Dán một hoặc nhiều link ở trên để bắt đầu.",
            "secondary",
            wrap=True,
        )
        self.content.addWidget(self.empty)
        self.cards = QVBoxLayout()
        self.cards.setSpacing(6)
        self.content.addLayout(self.cards)
        self.content.addStretch(1)

        self._timer = QTimer(self)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()
        self.refresh()

    def set_folder(self, folder: Path) -> None:
        self._folder = folder
        self.folder_label.set_full_text(str(folder))

    def download(self) -> None:
        links = extract_links(self.link.text())
        if not links:
            message = "Chưa thấy link nào. Link phải bắt đầu bằng https://."
            self.info.show_message(message if self.link.text().strip() else "Dán link video trước.")
            self.link.setFocus()
            return
        problems = []
        for link in links:
            try:
                if self._manager.add(link, self.quality.currentData(), self._folder) is None:
                    problems.append(f"Link này đang được tải rồi: {link}")
            except InvalidUrlError:
                problems.append(f"Link không hợp lệ: {link}")
        self.info.show_message("\n".join(problems), "warning")
        if len(problems) < len(links):
            self.link.clear()
        self.refresh()

    def refresh(self) -> None:
        items = self._manager.items()
        current = {item.id for item in items}
        for key in [key for key in self._cards if key not in current]:
            self._cards.pop(key).deleteLater()
        for item in reversed(items):
            if item.id not in self._cards:
                card = DownloadCard(item, self._manager)
                card.dub_requested.connect(self.dub_requested)
                card.remove_requested.connect(self._forget)
                self._cards[item.id] = card
                self.cards.insertWidget(0, card)
        for card in self._cards.values():
            card.refresh()
        self.empty.setVisible(not items)
        self.clear.setVisible(any(item.state == "done" for item in items))

    def _paste(self) -> None:
        clipboard = QGuiApplication.clipboard()
        text = clipboard.text() if clipboard else ""
        links = extract_links(text)
        self.link.setText(" ".join(links) if links else text.strip())
        self.link.setFocus()
        if not links:
            self.info.show_message("Bộ nhớ tạm chưa có link nào. Sao chép link video rồi thử lại.")

    def _forget(self, item: Download) -> None:
        self._manager.remove(item)
        self.refresh()

    def _clear_finished(self) -> None:
        for item in self._manager.items():
            if item.state == "done":
                self._manager.remove(item)
        self.refresh()


def open_path(path: Path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))


