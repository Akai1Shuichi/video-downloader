"""Page for translating a video: choose it, correct the lines, export the result."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QSettings, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
from PyQt6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QProgressBar,
    QSlider,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from video_downloader.desktop.download_page import open_path
from video_downloader.desktop.jobs import IDLE_STATES, Job, JobConflict, JobManager, JobRequest
from video_downloader.desktop.player import VideoPlayer
from video_downloader.desktop.script_table import ScriptTable
from video_downloader.desktop.theme import TOKENS
from video_downloader.desktop.widgets import (
    Card,
    ElidedLabel,
    InfoBar,
    Page,
    SettingCard,
    Thumbnail,
    ToggleSwitch,
    button,
    explain,
    format_number,
    label,
    run_in_background,
    set_property,
)
from video_downloader.dubbing.gemini import KEY_NAME as GEMINI_KEY
from video_downloader.dubbing.model_store import DEFAULT_MODEL_DIR
from video_downloader.dubbing.models import Cover
from video_downloader.dubbing.pipeline import DubOptions
from video_downloader.dubbing.settings import read_setting
from video_downloader.dubbing.vibi import HttpTransport, list_capcut_voices, load_config
from video_downloader.errors import InvalidUrlError
from video_downloader.url_utils import extract_links, normalize_url

VIDEO_SUFFIXES = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"}
RESULT_SUFFIX = ".vi.mp4"
SAMPLE_DIR = DEFAULT_MODEL_DIR.parent / "voice-samples"
PREVIEW_SECONDS = 60.0

SCREEN, SPEECH, WHISPER = "screen", "speech", "whisper"
STEPS = (
    ("download", "Tải video"),
    ("listen", "Lấy lời thoại"),
    ("translate", "Dịch"),
    ("review", "Sửa lời"),
    ("voice", "Lồng tiếng"),
    ("render", "Xuất video"),
)
RUNNING = {
    "download": "Đang tải video",
    "listen": "Đang nghe lời thoại",
    "translate": "Đang dịch sang tiếng Việt",
    "voice": "Đang đọc tiếng Việt",
    "render": "Đang xuất video",
}
VOICE_NAMES = {
    "7102355709945188865": "Nữ dễ thương",
    "7252594014782755330": "Bé gái",
    "7264854897953083905": "Nữ phổ thông",
    "7102355803792740865": "Nam tự tin",
}


def fetch_voices() -> dict[str, Any]:
    config = load_config()
    if not config.api_key:
        return {"voices": [], "default": None, "credits": None}
    transport = HttpTransport(config)
    return {
        "voices": list_capcut_voices(transport),
        "default": config.voice_id if config.provider == "capcut" else None,
        "credits": transport.call("GET", "/v1/auth/me").get("credit_balance"),
    }


def fetch_sample(voice_id: str) -> Path:
    """Download the free sample of a voice once."""
    target = SAMPLE_DIR / f"{voice_id}.mp3"
    if not target.is_file():
        config = load_config()
        url = f"{config.base_url}/v1/capcut/voices/{voice_id}/preview"
        audio = HttpTransport(config).download(url)
        SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
        target.write_bytes(audio)
    return target


def grab_frame(path: Path) -> bytes:
    """Return one picture of a video as JPEG."""
    command = [
        "ffmpeg", "-nostdin", "-v", "error", "-ss", "1", "-i", str(path), "-frames:v", "1",
        "-vf", "scale=480:-2", "-f", "image2", "-c:v", "mjpeg", "-",
    ]
    return subprocess.run(command, capture_output=True, check=False, timeout=20).stdout


def is_video(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_SUFFIXES and path.is_file()


class DropArea(QFrame):
    """The first step: drop, choose, or link a video."""

    changed = pyqtSignal()

    def __init__(self, folder: Callable[[], Path]) -> None:
        super().__init__()
        self._folder = folder
        self.path: Path | None = None
        self.setObjectName("drop_area")
        self.setAcceptDrops(True)
        self.setMinimumHeight(188)
        self.picture = Thumbnail(176, 112)
        self.title = ElidedLabel(name="subtitle")
        self.detail = label("", "secondary", wrap=True)
        self.choose = button("Chọn file", "folder")
        self.choose.clicked.connect(self._browse)
        self.recent = button("Video gần đây", "clock")
        self.recent_menu = QMenu(self)
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self.recent.setMenu(self.recent_menu)
        self.link = QLineEdit()
        self.link.setPlaceholderText("Hoặc dán link video vào đây")
        self.link.setAccessibleName("Link video")
        self.link.setClearButtonEnabled(True)
        self.link.textChanged.connect(self._link_changed)

        buttons = QHBoxLayout()
        buttons.addWidget(self.choose)
        buttons.addWidget(self.recent)
        buttons.addStretch(1)
        texts = QVBoxLayout()
        texts.setSpacing(6)
        texts.addStretch(1)
        texts.addWidget(self.title)
        texts.addWidget(self.detail)
        texts.addSpacing(6)
        texts.addLayout(buttons)
        texts.addWidget(self.link)
        texts.addStretch(1)
        row = QHBoxLayout(self)
        row.setContentsMargins(24, 20, 24, 20)
        row.setSpacing(24)
        row.addWidget(self.picture)
        row.addLayout(texts, 1)
        self.set_video(None)

    def source(self) -> str:
        """Return the chosen file or a checked link; raise ``InvalidUrlError`` for a bad one."""
        text = self.link.text().strip()
        if text:
            links = extract_links(text)
            return normalize_url(links[0] if links else text)
        return str(self.path) if self.path else ""

    def set_video(self, path: Path | None) -> None:
        self.path = path
        self.picture.clear_picture()
        if path is None:
            self.title.set_full_text("Kéo thả video vào đây")
            self.detail.setText("MP4, MKV, MOV, WEBM hoặc AVI")
        else:
            self.link.clear()
            self.title.set_full_text(path.name)
            self.detail.setText(f"Trong thư mục {path.parent}")

            def show(data: bytes, chosen: Path = path) -> None:
                if self.path == chosen:
                    self.picture.set_picture(data)

            run_in_background(lambda: grab_frame(path), show)
        self.changed.emit()

    def _link_changed(self, text: str) -> None:
        if text.strip() and self.path:
            self.set_video(None)
        self.changed.emit()

    def _browse(self) -> None:
        patterns = " ".join(f"*{suffix}" for suffix in sorted(VIDEO_SUFFIXES))
        name, _filter = QFileDialog.getOpenFileName(
            self, "Chọn video", str(self._folder()), f"Video ({patterns})"
        )
        if name:
            self.set_video(Path(name))

    def _fill_recent(self) -> None:
        self.recent_menu.clear()
        folder = self._folder()
        videos = sorted(
            (
                path
                for path in (folder.iterdir() if folder.is_dir() else [])
                if is_video(path)
                and not path.name.endswith(RESULT_SUFFIX)
                and ".partial." not in path.name
            ),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )[:12]
        for path in videos:
            name = path.name if len(path.name) <= 60 else f"{path.name[:57]}…"
            action = self.recent_menu.addAction(name.replace("&", "&&"))
            assert action is not None
            action.triggered.connect(lambda _on, chosen=path: self.set_video(chosen))
        if not videos:
            action = self.recent_menu.addAction("Chưa có video nào")
            assert action is not None
            action.setEnabled(False)

    def dragEnterEvent(self, event: QDragEnterEvent | None) -> None:  # noqa: N802
        if event and self._dropped(event):
            set_property(self, "active", True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, _event: QDragLeaveEvent | None) -> None:  # noqa: N802
        set_property(self, "active", False)

    def dropEvent(self, event: QDropEvent | None) -> None:  # noqa: N802
        set_property(self, "active", False)
        if event and (path := self._dropped(event)):
            self.set_video(path)

    @staticmethod
    def _dropped(event: QDropEvent) -> Path | None:
        data = event.mimeData()
        for url in data.urls() if data else []:
            path = Path(url.toLocalFile())
            if url.isLocalFile() and is_video(path):
                return path
        return None


class StartPage(Page):
    started = pyqtSignal()

    def __init__(self, folder: Callable[[], Path], preferences: QSettings) -> None:
        super().__init__("Vietsub và lồng tiếng")
        self.drop = DropArea(folder)
        self.origin = QComboBox()
        self.origin.addItem("Đọc phụ đề trên hình", SCREEN)
        self.origin.addItem("Nghe tiếng Trung, Anh, Nhật, Hàn", SPEECH)
        self.origin.addItem("Nghe tiếng khác", WHISPER)
        saved = self.origin.findData(preferences.value("origin", SCREEN))
        self.origin.setCurrentIndex(max(0, saved))
        self.origin.currentIndexChanged.connect(
            lambda _index: preferences.setValue("origin", self.origin.currentData())
        )
        self.length = QComboBox()
        self.length.addItem("60 giây đầu", PREVIEW_SECONDS)
        self.length.addItem("Cả video", None)
        self.automatic = ToggleSwitch(name="Xuất luôn, không dừng để sửa")
        self.start = button("Bắt đầu dịch", name="btn_primary")
        self.start.setMinimumHeight(36)
        self.start.setMinimumWidth(160)
        self.start.clicked.connect(self.started)

        self.content.addWidget(self.drop)
        self.content.addSpacing(8)
        self.content.addWidget(
            SettingCard(
                "text",
                "Lấy lời thoại từ đâu",
                "Video có sẵn phụ đề Trung hoặc Anh thì đọc trên hình thường đúng hơn nghe.",
                self.origin,
            )
        )
        self.content.addWidget(
            SettingCard(
                "clock", "Độ dài", "Nên thử 60 giây trước khi làm cả video.", self.length
            )
        )
        self.content.addWidget(
            SettingCard(
                "auto",
                "Xuất luôn, không dừng để sửa",
                "Bỏ qua bước xem lại lời dịch.",
                self.automatic,
            )
        )
        row = QHBoxLayout()
        row.setContentsMargins(0, 12, 0, 0)
        row.addStretch(1)
        row.addWidget(self.start)
        self.content.addLayout(row)
        self.content.addStretch(1)


class ExportCard(Card):
    """Voice and picture settings used when the video is exported."""

    changed = pyqtSignal()
    listen_failed = pyqtSignal(str)

    def __init__(self, preferences: QSettings) -> None:
        super().__init__()
        self._preferences = preferences
        self._output = QAudioOutput(self)
        self._sample = QMediaPlayer(self)
        self._sample.setAudioOutput(self._output)

        self.voices = QComboBox()
        self.voices.setAccessibleName("Giọng đọc")
        self.voices.setPlaceholderText("Đang tải giọng")
        self.voices.currentIndexChanged.connect(self._voice_changed)
        self.listen = button("Nghe thử")
        self.listen.setEnabled(False)
        self.listen.clicked.connect(self._play_sample)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 50)
        self.volume.setAccessibleName("Tiếng gốc")
        self.volume_text = label("", "secondary")
        self.volume.valueChanged.connect(lambda v: self.volume_text.setText(f"{v}%"))
        self.volume.setValue(self._number("volume", 12))
        self.volume.sliderReleased.connect(
            lambda: preferences.setValue("volume", self.volume.value())
        )
        self.speak = self._switch("speak", "Lồng tiếng Việt")
        self.subtitles = self._switch("subtitles", "Gắn phụ đề Việt")
        self.cover = self._switch("cover", "Che phụ đề gốc")

        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 12)
        box.setSpacing(8)
        for title, switch in (
            ("Lồng tiếng Việt", self.speak),
            ("Gắn phụ đề Việt", self.subtitles),
            ("Che phụ đề gốc", self.cover),
        ):
            row = QHBoxLayout()
            row.addWidget(label(title), 1)
            row.addWidget(switch)
            box.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(label("Giọng đọc"))
        row.addWidget(self.voices, 1)
        row.addWidget(self.listen)
        box.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(label("Tiếng gốc"))
        row.addWidget(self.volume, 1)
        row.addWidget(self.volume_text)
        box.addLayout(row)

    def _number(self, name: str, default: int) -> int:
        try:
            return int(self._preferences.value(name, default))
        except (TypeError, ValueError):
            return default

    def _switch(self, name: str, title: str) -> ToggleSwitch:
        switch = ToggleSwitch(bool(self._number(name, 1)), title)
        switch.toggled.connect(lambda on: self._preferences.setValue(name, int(on)))
        switch.toggled.connect(lambda _on: self.changed.emit())
        return switch

    def show_voices(self, voices: list[dict[str, str]], default: str | None) -> None:
        wanted = self.voice() or self._preferences.value("voice") or default
        self.voices.blockSignals(True)
        self.voices.clear()
        for item in voices:
            self.voices.addItem(VOICE_NAMES.get(item["id"], item["name"]), item["id"])
        self.voices.setCurrentIndex(max(0, self.voices.findData(wanted)) if voices else -1)
        self.voices.blockSignals(False)
        self.voices.setPlaceholderText("Chưa có giọng")
        for widget in (self.voices, self.listen):
            widget.setEnabled(bool(voices))
        self.changed.emit()

    def voice(self) -> str | None:
        return self.voices.currentData()

    def _voice_changed(self, _index: int) -> None:
        if self.voice():
            self._preferences.setValue("voice", self.voice())
        self.changed.emit()

    def _play_sample(self) -> None:
        voice = self.voice()
        if voice:
            self.listen.setEnabled(False)
            run_in_background(lambda: fetch_sample(voice), self._sample_ready, self._failed)

    def _sample_ready(self, path: Path) -> None:
        self.listen.setEnabled(True)
        self._sample.setSource(QUrl())
        self._sample.setSource(QUrl.fromLocalFile(str(path)))
        self._sample.play()

    def _failed(self, message: str) -> None:
        self.listen.setEnabled(True)
        self.listen_failed.emit(f"Không nghe thử được giọng này. {message}")


class DubPage(QStackedWidget):
    settings_requested = pyqtSignal()
    credits_changed = pyqtSignal(object)
    """The ViBi credits that are left, or ``None`` when there is no key."""

    def __init__(
        self,
        manager: JobManager,
        preferences: QSettings,
        voice_loader: Callable[[], dict[str, Any]] = fetch_voices,
    ) -> None:
        super().__init__()
        self._manager = manager
        self._voice_loader = voice_loader
        self._job: Job | None = None
        self._seen: tuple[object, ...] = ()
        self._credits: int | None = None
        self._covers: list[Cover] = []
        self.first = StartPage(lambda: manager.output_dir, preferences)
        self.first.started.connect(self.start)
        self.export = ExportCard(preferences)
        self.export.changed.connect(self._settings_changed)
        self.addWidget(self.first)
        self.addWidget(self._build_editor())
        self.export.listen_failed.connect(self.info.show_message)
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._refresh)
        self.reload_services()

    def _build_editor(self) -> QWidget:
        page = QWidget()
        self.back = button("", "back", "btn_icon", "Làm video khác")
        self.back.clicked.connect(self.leave)
        self.name = ElidedLabel(name="subtitle")
        self.cancel = button("Dừng", name="btn_danger")
        self.cancel.clicked.connect(self._cancel)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(self.back)
        head.addWidget(self.name, 1)
        head.addWidget(self.cancel)

        self.steps = [label(text, "caption") for _key, text in STEPS]
        self.steps_row = QWidget()
        steps = QHBoxLayout(self.steps_row)
        steps.setContentsMargins(0, 0, 0, 0)
        steps.setSpacing(4)
        for step in self.steps:
            steps.addWidget(step, 1)
        self.status = label("", "secondary", wrap=True)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.info = InfoBar()

        self.player = VideoPlayer()
        self.player.position_changed.connect(self._follow)
        left = QWidget()
        left.setMinimumWidth(340)
        box = QVBoxLayout(left)
        box.setContentsMargins(0, 0, 6, 0)
        box.setSpacing(10)
        box.addWidget(self.player, 1)
        box.addWidget(self.export)

        self.script = ScriptTable()
        self.script.edited.connect(self._save)
        self.script.line_chosen.connect(self.player.play_from)
        self.waiting = label(
            "Lời thoại sẽ hiện ở đây khi dịch xong.",
            "secondary",
            wrap=True,
        )
        self.waiting.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.note = label("", "secondary", wrap=True)
        self.open_result = button("Mở video", "play")
        self.open_result.clicked.connect(lambda: self._open(self._result()))
        self.open_folder = button("", "folder", tip="Mở thư mục chứa video")
        self.open_folder.clicked.connect(lambda: self._open(self._manager.output_dir))
        self.render_button = button("Xuất video", name="btn_primary")
        self.render_button.setMinimumHeight(34)
        self.render_button.clicked.connect(self.render_video)
        actions = QHBoxLayout()
        actions.addWidget(self.note, 1)
        actions.addWidget(self.open_folder)
        actions.addWidget(self.open_result)
        actions.addWidget(self.render_button)
        right = QWidget()
        right.setMinimumWidth(360)
        box = QVBoxLayout(right)
        box.setContentsMargins(6, 0, 0, 0)
        box.setSpacing(10)
        box.addWidget(self.script, 1)
        box.addWidget(self.waiting, 1)
        box.addLayout(actions)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(left)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 4)
        self.splitter.setStretchFactor(1, 6)
        self.splitter.setSizes([400, 560])
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 16, 24, 20)
        layout.setSpacing(10)
        for widget in (head, self.steps_row, self.status, self.progress, self.info):
            if isinstance(widget, QHBoxLayout):
                layout.addLayout(widget)
            else:
                layout.addWidget(widget)
        layout.addWidget(self.splitter, 1)
        return page

    # Services

    def reload_services(self) -> None:
        """Check the keys and load the voices again, for example after a key was saved."""
        if read_setting(GEMINI_KEY):
            self.first.info.hide()
        else:
            self.first.info.show_message(
                "Cần key Gemini để dịch. Key miễn phí, chỉ phải nhập một lần.",
                "warning", "Mở Cài đặt", self.settings_requested.emit,
            )
        run_in_background(self._voice_loader, self._show_voices, self._voices_failed)

    def _show_voices(self, data: dict[str, Any]) -> None:
        self._credits = data["credits"]
        self.credits_changed.emit(self._credits)
        self.export.show_voices(data["voices"], data["default"])
        if not data["voices"] and self.export.speak.isChecked():
            self.info.show_message(
                "Cần key ViBi để lồng tiếng. Nếu chưa có key, tắt Lồng tiếng Việt.",
                "warning", "Mở Cài đặt", self.settings_requested.emit,
            )
        elif self.info.text().startswith("Cần key ViBi"):
            self.info.hide()

    def _voices_failed(self, message: str) -> None:
        if not self.export.voices.count():
            self.info.show_message(
                f"Không tải được danh sách giọng. {message}", "warning", "Thử lại",
                self.reload_services,
            )

    # Job

    def choose(self, path: Path) -> None:
        """Offer a video that was just downloaded."""
        if self.busy():
            self.info.show_message("Đang làm một video. Đợi xong hoặc bấm Dừng trước.", "warning")
            return
        self.leave()
        self.first.drop.set_video(path)

    def leave(self) -> None:
        if self.busy():
            return
        self._timer.stop()
        self.player.load(None)
        self._job = None
        self.setCurrentIndex(0)

    def busy(self) -> bool:
        return self._job is not None and self._job.state not in IDLE_STATES

    def _request(self, source: str) -> JobRequest:
        origin = self.first.origin.currentData()
        return JobRequest(
            source=source,
            voice_id=self.export.voice(),
            options=DubOptions(
                add_voice=self.export.speak.isChecked(),
                add_subtitles=self.export.subtitles.isChecked(),
                cover_original=self.export.cover.isChecked(),
                original_volume=self.export.volume.value() / 100,
                preview_seconds=self.first.length.currentData(),
                from_screen=origin == SCREEN,
            ),
            engine="whisper" if origin == WHISPER else "sensevoice",
            review=not self.first.automatic.isChecked(),
        )

    def start(self) -> None:
        try:
            source = self.first.drop.source()
        except InvalidUrlError:
            self.first.info.show_message(
                "Link không hợp lệ. Chép nguyên link, bắt đầu bằng https://."
            )
            return
        if not source:
            self.first.info.show_message("Chọn một video hoặc dán link trước.")
            return
        if not read_setting(GEMINI_KEY):
            self.reload_services()
            return
        self.first.info.hide()
        self.info.hide()
        self.player.load(None)
        self.script.set_lines([])
        self._watch(self._manager.create(self._request(source)))
        self.setCurrentIndex(1)
        # Otherwise the focus moves from the start button to the stop button.
        self.widget(1).setFocus()

    def render_video(self) -> None:
        if self._job is None:
            return
        if not self.export.speak.isChecked() and not self.export.subtitles.isChecked():
            self.info.show_message("Bật lồng tiếng hoặc phụ đề Việt, ít nhất một.")
            return
        self.info.hide()
        self.player.pause()
        old = self._job.request
        new = self._request(old.source)
        # The length and the origin belong to the lines that are being edited.
        options = DubOptions(
            add_voice=new.options.add_voice,
            add_subtitles=new.options.add_subtitles,
            cover_original=new.options.cover_original,
            original_volume=new.options.original_volume,
            preview_seconds=old.options.preview_seconds,
            from_screen=old.options.from_screen,
        )
        try:
            self._manager.render(
                self._job, JobRequest(old.source, new.voice_id, options, old.engine, old.review)
            )
        except JobConflict as exc:
            self.info.show_message(str(exc))
            return
        self._watch(self._job)

    def _watch(self, job: Job) -> None:
        self._job = job
        self._seen = ()
        self.note.clear()
        self._timer.start()
        self._refresh()

    def _cancel(self) -> None:
        if self._job:
            try:
                self._manager.request_cancel(self._job)
            except JobConflict:
                return
            self._refresh()

    def _save(self) -> None:
        if self._job is None:
            return
        try:
            self._manager.save_subtitles(self._job, self.script.texts())
        except (JobConflict, OSError) as exc:
            self.info.show_message(f"Chưa lưu được lời thoại. {exc}")
            return
        if not all(self.script.texts()):
            # An emptied line is removed; reload once the cell editor has closed.
            QTimer.singleShot(0, self._load_script)
        self._show_cost()

    def _load_script(self) -> None:
        if self._job:
            self.script.set_lines(self._manager.subtitles(self._job))
            self._covers = self._manager.covers(self._job)

    def _refresh(self) -> None:
        job = self._job
        if job is None:
            return
        # The job runs in another thread: read its state once, so that every control below
        # agrees, and read it first, so that a later change is noticed by the next refresh.
        state = job.state
        phase, percent = job.phase, job.percent
        busy = state not in IDLE_STATES
        cancelling = job.cancel and busy
        seen = (job, state, phase, percent, cancelling)
        if seen == self._seen:
            return
        changed = self._seen[:2] != seen[:2]
        self._seen = seen
        self.cancel.setEnabled(busy and not cancelling)
        self.back.setEnabled(not busy)
        self.progress.setVisible(busy)
        self.progress.setRange(0, 0 if percent is None else 100)
        self.progress.setValue(percent or 0)
        self._show_steps(len(STEPS) if state == "done" else self._position(phase))
        self.status.setText(self._status_text(job, state, phase, percent, cancelling))
        # The settings are read when the export starts, so they can be chosen while waiting.
        exporting = phase in {"voice", "render"} or not job.request.review
        self.export.setEnabled(not (busy and exporting))
        if changed:
            self._show_state(job, state, busy)

    def _show_state(self, job: Job, state: str, busy: bool) -> None:
        source = Path(job.request.source)
        video = job.project.video if job.project else job.video
        if video is None and source.is_file():
            video = source
        script = bool(job.project and job.project.subtitles.is_file())
        self.name.set_full_text(video.name if video else job.request.source)
        if job.error:
            detail = " ".join(job.error["detail"].split())[:220]
            self.info.show_message(
                f"{explain(job.error)}\n{detail}", "error", "Thử lại",
                self.render_video if script else self._restart,
            )
        self.script.setVisible(script)
        self.waiting.setVisible(not script)
        self.script.set_editable(not busy)
        self.render_button.setEnabled(script and not busy)
        done = state == "done" and self._result() is not None
        self.open_result.setEnabled(done)
        self.open_result.setToolTip("" if done else "Xuất video xong mới mở được")
        if script and not busy:
            self._load_script()
        self._show_cost()
        if busy:
            # Show the video while waiting; an exported file may be about to be replaced.
            self.player.load(video)
            return
        self.player.load(self._result() if done else video, reload=done)
        if done:
            QTimer.singleShot(3000, self._reload_credits)

    def _restart(self) -> None:
        if self._job:
            self.info.hide()
            self._watch(self._manager.create(self._job.request))

    def _reload_credits(self) -> None:
        run_in_background(self._voice_loader, self._show_voices)

    def _status_text(
        self, job: Job, state: str, phase: str, percent: int | None, cancelling: bool
    ) -> str:
        if cancelling:
            return "Đang dừng, chờ xong bước hiện tại"
        if state == "running":
            text = RUNNING.get(phase, "Đang làm")
            if phase == "listen" and job.request.options.from_screen:
                text = "Đang đọc phụ đề trên hình"
            return text + (f" {percent}%" if percent is not None else "")
        return {
            "queued": "Đang chuẩn bị",
            "review": "Đã dịch xong, đang chờ bạn xem lại",
            "done": f"Đã xuất {result.name}" if (result := self._result()) else "",
            "cancelled": "Đã dừng. Phần đã làm được giữ lại.",
        }.get(state, "")

    @staticmethod
    def _position(phase: str) -> int:
        return next((n for n, (key, _text) in enumerate(STEPS) if key == phase), -1)

    def _show_steps(self, position: int) -> None:
        for number, step in enumerate(self.steps):
            reached = number <= position
            line = TOKENS["accent" if reached else "stroke_control"]
            text = TOKENS["text_primary" if number == position else "text_secondary"]
            step.setStyleSheet(
                f"border-top: 3px solid {line}; padding-top: 5px;"
                f"color: {text};"
                f"font-weight: {600 if number == position else 400};"
            )

    def _result(self) -> Path | None:
        project = self._job.project if self._job else None
        return project.target.resolve() if project and project.target.is_file() else None

    def _show_cost(self) -> None:
        job = self._job
        if job is None or job.project is None or self.busy():
            self.note.clear()
            return
        self.render_button.setText("Xuất lại" if job.state == "done" else "Xuất video")
        if not self.export.speak.isChecked() or not self.export.voice():
            self.note.setText("Không tốn credit")
            return
        cost = self._manager.estimate_credits(job, self.export.voice())
        text = f"Khoảng {format_number(cost)} credit" if cost else "Không tốn thêm credit"
        self.note.setText(text)

    def _settings_changed(self) -> None:
        self._show_cost()
        self._follow(self.player.position())

    def _follow(self, seconds: float) -> None:
        text = self.script.follow(seconds)
        # The exported video already contains the subtitles.
        exported = self._job is not None and self._job.state == "done"
        if exported:
            self.player.set_subtitle("")
            return
        cover = None
        if self.export.cover.isChecked():
            cover = next((item for item in self._covers if item.start <= seconds < item.end), None)
        self.player.set_subtitle(text if self.export.subtitles.isChecked() else "", cover)

    @staticmethod
    def _open(path: Path | None) -> None:
        if path:
            open_path(path)

    def shut_down(self) -> None:
        self._cancel()
        self._timer.stop()
        self.player.load(None)
