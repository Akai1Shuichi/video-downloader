"""Main window: title bar, collapsible navigation, and the pages."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QSettings, QSize, Qt, QThreadPool
from PyQt6.QtGui import QCloseEvent, QResizeEvent
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from video_downloader.desktop.download_page import DownloadPage
from video_downloader.desktop.downloads import DownloadManager
from video_downloader.desktop.dub_page import DubPage, fetch_voices
from video_downloader.desktop.jobs import JobManager
from video_downloader.desktop.settings_page import SettingsPage
from video_downloader.desktop.theme import TOKENS, apply_theme, icon
from video_downloader.desktop.widgets import button, format_number, label, set_property

TITLE = "Tải video và vietsub"
EXPANDED_FROM = 1008  # Narrower windows start with only the icons.


class NavButton(QPushButton):
    """Entry of the navigation; only its icon is shown while the sidebar is collapsed."""

    def __init__(self, text: str, icon_name: str) -> None:
        super().__init__()
        self._text = text
        self.setObjectName("nav_btn")
        self.setCheckable(True)
        self.setIcon(icon(icon_name))
        self.setIconSize(QSize(18, 18))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(text)

    def set_compact(self, compact: bool) -> None:
        self.setText("" if compact else f"  {self._text}")
        self.setToolTip(self._text if compact else "")


class MainWindow(QMainWindow):
    def __init__(
        self,
        output_dir: Path,
        preferences: QSettings,
        downloads: DownloadManager | None = None,
        jobs: JobManager | None = None,
        voice_loader: Callable[[], dict[str, Any]] = fetch_voices,
    ) -> None:
        super().__init__()
        self._preferences = preferences
        folder = Path(str(preferences.value("folder") or output_dir))
        self.downloads = downloads or DownloadManager()
        self.jobs = jobs or JobManager(folder)
        self.jobs.output_dir = folder
        self._compact: bool | None = None
        self._pane_choice: bool | None = None
        self.setWindowTitle(TITLE)
        self.setWindowIcon(icon("subtitles", TOKENS["accent"], 32))
        self.setMinimumSize(820, 600)
        self.resize(1180, 760)

        self.download_page = DownloadPage(self.downloads, folder, preferences)
        self.dub_page = DubPage(self.jobs, preferences, voice_loader)
        self.settings_page = SettingsPage(folder)
        self.pages = QStackedWidget()
        for page in (self.download_page, self.dub_page, self.settings_page):
            self.pages.addWidget(page)

        root = QWidget()
        root.setObjectName("window_root")
        column = QVBoxLayout(root)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self._build_title_bar())
        row = QHBoxLayout()
        row.setSpacing(0)
        row.addWidget(self._build_sidebar())
        container = QFrame()
        container.setObjectName("content_container")
        inner = QVBoxLayout(container)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.addWidget(self.pages)
        row.addWidget(container, 1)
        column.addLayout(row, 1)
        self.setCentralWidget(root)

        self.download_page.dub_requested.connect(self._dub)
        self.download_page.folder_requested.connect(self.choose_folder)
        self.settings_page.folder_requested.connect(self.choose_folder)
        self.settings_page.keys_changed.connect(self.dub_page.reload_services)
        self.dub_page.settings_requested.connect(lambda: self.show_page(2))
        self.dub_page.credits_changed.connect(self._show_credits)
        self.show_page(0)
        self._arrange_pane()
        self.download_page.link.setFocus()

    def _build_title_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("title_bar")
        bar.setFixedHeight(48)
        menu = button("", "menu", "btn_icon", "Thu gọn hoặc mở rộng menu")
        menu.clicked.connect(self._toggle_pane)
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 6, 16, 6)
        row.setSpacing(10)
        row.addWidget(menu)
        row.addWidget(label(TITLE, "app_title"))
        row.addStretch(1)
        return bar

    def _build_sidebar(self) -> QWidget:
        self.pane = QFrame()
        self.pane.setObjectName("sidebar")
        column = QVBoxLayout(self.pane)
        column.setContentsMargins(0, 4, 0, 10)
        column.setSpacing(2)
        self.nav = [
            NavButton("Tải video", "download"),
            NavButton("Vietsub", "subtitles"),
            NavButton("Cài đặt", "settings"),
        ]
        group = QButtonGroup(self)
        for number, entry in enumerate(self.nav):
            group.addButton(entry)
            entry.clicked.connect(lambda _on, index=number: self.show_page(index))
            column.addWidget(entry)
        column.addStretch(1)
        self.chip = label("", "service_chip")
        self.chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        footer = QHBoxLayout()
        footer.setContentsMargins(12, 0, 12, 0)
        footer.addWidget(self.chip)
        column.addLayout(footer)
        self._show_credits(None)
        return self.pane

    def _show_credits(self, credits: int | None) -> None:
        known = credits is not None
        self.chip.setText(f"ViBi: {format_number(credits)} credit" if known else "Chưa có key ViBi")
        set_property(self.chip, "state", "ok" if known else "")

    def show_page(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        self.nav[index].setChecked(True)

    def _dub(self, path: Path) -> None:
        self.dub_page.choose(path)
        self.show_page(1)

    def choose_folder(self) -> None:
        name = QFileDialog.getExistingDirectory(
            self, "Chọn thư mục lưu video", str(self.jobs.output_dir)
        )
        if name:
            self.set_folder(Path(name))

    def set_folder(self, folder: Path) -> None:
        self._preferences.setValue("folder", str(folder))
        self.jobs.output_dir = folder
        self.download_page.set_folder(folder)
        self.settings_page.set_folder(folder)

    def _toggle_pane(self) -> None:
        self._pane_choice = not self._compact
        self._arrange_pane()

    def resizeEvent(self, event: QResizeEvent | None) -> None:  # noqa: N802
        super().resizeEvent(event)
        if event and (event.oldSize().width() < EXPANDED_FROM) != (self.width() < EXPANDED_FROM):
            self._pane_choice = None
        self._arrange_pane()

    def _arrange_pane(self) -> None:
        compact = self.width() < EXPANDED_FROM if self._pane_choice is None else self._pane_choice
        if compact == self._compact:
            return
        self._compact = compact
        self.pane.setFixedWidth(56 if compact else 240)
        self.chip.setVisible(not compact)
        for entry in self.nav:
            entry.set_compact(compact)

    def closeEvent(self, event: QCloseEvent | None) -> None:  # noqa: N802
        if event is None:
            return
        if self.dub_page.busy() or self.downloads.busy():
            answer = QMessageBox.question(
                self,
                "Đang có việc chưa xong",
                "Đóng app sẽ dừng việc đang làm. Phần đã xong được giữ lại. Đóng luôn?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        for item in self.downloads.items():
            self.downloads.cancel(item)
        self.dub_page.shut_down()
        event.accept()


def run_app(output_dir: Path) -> int:
    # Qt otherwise prints codec details of every opened video to the terminal.
    os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.*=false")
    app = QApplication(sys.argv[:1])
    app.setApplicationName(TITLE)
    apply_theme(app)
    window = MainWindow(output_dir.resolve(), QSettings("video-downloader", "app"))
    window.show()
    code = app.exec()
    # Let short network calls end before Qt removes the objects that they report to.
    if pool := QThreadPool.globalInstance():
        pool.waitForDone(3000)
    return code
