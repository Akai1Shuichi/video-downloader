"""Page for the video folder and the keys of the online services."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from video_downloader.desktop.download_page import open_path
from video_downloader.desktop.widgets import Card, Page, SettingCard, button, label, set_name
from video_downloader.dubbing.gemini import KEY_NAME as GEMINI_KEY
from video_downloader.dubbing.settings import read_setting, save_setting
from video_downloader.dubbing.vibi import KEY_NAME as VIBI_KEY


class KeyCard(Card):
    """Shows whether a key is stored and lets the user replace it, without revealing it."""

    saved = pyqtSignal()

    def __init__(
        self, name: str, title: str, detail: str, address: str, save: Callable[[str, str], None]
    ) -> None:
        super().__init__()
        self._name = name
        self._save = save
        self.state = label("", "secondary")
        get = button("Lấy key", name="btn_subtle")
        get.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(address)))
        head = QHBoxLayout()
        head.addWidget(label(title))
        head.addStretch(1)
        head.addWidget(self.state)
        head.addWidget(get)
        self.field = QLineEdit()
        self.field.setEchoMode(QLineEdit.EchoMode.Password)
        self.field.setAccessibleName(title)
        self.field.returnPressed.connect(self._store)
        self.store = button("Lưu key")
        self.store.clicked.connect(self._store)
        self.store.setEnabled(False)
        self.field.textChanged.connect(lambda text: self.store.setEnabled(bool(text.strip())))
        row = QHBoxLayout()
        row.addWidget(self.field, 1)
        row.addWidget(self.store)
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 14)
        box.setSpacing(6)
        box.addLayout(head)
        box.addLayout(row)
        self.setToolTip(f"{detail}\nKey chỉ lưu trong máy này.")
        self._show_state()

    def _show_state(self) -> None:
        found = bool(read_setting(self._name))
        self.state.setText("Đã có key" if found else "Chưa có key")
        set_name(self.state, "success_text" if found else "secondary")
        self.field.setPlaceholderText("Dán key mới để thay" if found else "Dán key vào đây")

    def _store(self) -> None:
        value = self.field.text().strip()
        if not value:
            return
        try:
            self._save(self._name, value)
        except (OSError, ValueError) as exc:
            self.state.setText(f"Chưa lưu được: {exc}")
            return
        self.field.clear()
        self._show_state()
        self.saved.emit()


class SettingsPage(Page):
    folder_requested = pyqtSignal()
    keys_changed = pyqtSignal()

    def __init__(self, folder: Path) -> None:
        super().__init__("Cài đặt")
        self._folder = folder
        control = QWidget()
        row = QHBoxLayout(control)
        row.setContentsMargins(0, 0, 0, 0)
        show = button("Mở")
        show.clicked.connect(lambda: open_path(self._folder))
        change = button("Đổi thư mục")
        change.clicked.connect(self.folder_requested)
        row.addWidget(show)
        row.addWidget(change)
        self.content.addWidget(label("Lưu trữ", "section_heading"))
        self.folder_card = SettingCard("folder", "Thư mục video", "", control)
        self.folder_card.set_detail(str(folder))
        self.content.addWidget(self.folder_card)

        self.content.addSpacing(16)
        self.content.addWidget(label("Dịch vụ", "section_heading"))
        self.gemini = KeyCard(
            GEMINI_KEY,
            "Key Gemini",
            "Dùng để dịch lời thoại. Có gói miễn phí.",
            "https://aistudio.google.com/apikey",
            save_setting,
        )
        self.vibi = KeyCard(
            VIBI_KEY,
            "Key ViBi",
            "Dùng để đọc tiếng Việt. Giọng CapCut tốn khoảng 1 credit mỗi câu.",
            "https://vibi.pro",
            save_setting,
        )
        for card in (self.gemini, self.vibi):
            card.saved.connect(self.keys_changed)
            self.content.addWidget(card)
        self.content.addStretch(1)

    def set_folder(self, folder: Path) -> None:
        self._folder = folder
        self.folder_card.set_detail(str(folder))
