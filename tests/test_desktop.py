"""Offline tests of the queues and of the window, drawn without a screen."""

import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtMultimediaWidgets", exc_type=ImportError)

from PyQt6.QtCore import QSettings, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from video_downloader.desktop.downloads import DownloadManager  # noqa: E402
from video_downloader.desktop.jobs import JobConflict, JobManager, JobRequest  # noqa: E402
from video_downloader.desktop.script_table import VIETNAMESE  # noqa: E402
from video_downloader.desktop.theme import TOKENS, apply_theme  # noqa: E402
from video_downloader.desktop.window import MainWindow  # noqa: E402
from video_downloader.dubbing import settings  # noqa: E402
from video_downloader.dubbing.media import VideoInfo  # noqa: E402
from video_downloader.dubbing.models import Segment  # noqa: E402
from video_downloader.dubbing.pipeline import DubOptions, DubProject  # noqa: E402
from video_downloader.dubbing.subtitles import to_srt  # noqa: E402
from video_downloader.errors import VideoUnavailableError  # noqa: E402
from video_downloader.progress import ProgressEvent, ProgressStatus  # noqa: E402

VOICES = {
    "voices": [{"id": "1", "name": "Một"}, {"id": "2", "name": "Hai"}],
    "default": "2",
    "credits": 33011,
}


class FakePipeline:
    def __init__(self, status, hold, rendered) -> None:
        self.status, self.hold, self.rendered = status, hold, rendered

    def prepare(self, video: Path, output: Path, options: DubOptions) -> DubProject:
        self.status("Transcribing: 40%")
        work = output / f"{video.stem}.work"
        work.mkdir(exist_ok=True)
        project = DubProject(
            video, VideoInfo(100, 200, 9, True), 9, work, output / f"{video.stem}.vi.mp4"
        )
        if not project.subtitles.is_file():
            lines = [Segment(0, 1, "你好"), Segment(1, 2, "再见")]
            project.original_subtitles.write_text(to_srt(lines), encoding="utf-8")
            vi = [Segment(0, 1, "Xin chào"), Segment(1, 2, "Tạm biệt")]
            project.subtitles.write_text(to_srt(vi), encoding="utf-8")
            project.covers.write_text("[[0, 1, 0.2, 0.8, 0.8, 0.9]]")
        return project

    def render(self, project: DubProject, options: DubOptions) -> None:
        if self.hold:
            self.hold.wait(5)
        self.status("Voice: 5/10 lines")
        self.rendered.append(options)
        project.target.write_bytes(b"result")


class FakeService:
    """Download by calling ``state.download(url, folder, quality, progress, info)``."""

    def __init__(self, state, progress_callback, info_callback=None) -> None:
        self._state, self._progress, self._info = state, progress_callback, info_callback

    def download(self, url, folder, _name, quality):
        return self._state.download(url, folder, quality, self._progress, self._info)


@pytest.fixture
def state(tmp_path: Path):
    state = SimpleNamespace(folder=tmp_path, hold=None, download=None, requests=[], rendered=[])

    def pipeline_factory(request, status):
        state.requests.append(request)
        return FakePipeline(status, state.hold, state.rendered)

    def service_factory(**callbacks):
        return FakeService(state, **callbacks)

    state.jobs = JobManager(tmp_path, pipeline_factory, service_factory, lambda _v: "voice")
    state.downloads = DownloadManager(service_factory, lambda _address: None)
    (tmp_path / "clip.mp4").write_bytes(b"video")
    return state


@pytest.fixture(scope="module")
def app():
    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    return app


@pytest.fixture
def window(app, state, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    preferences = QSettings(str(state.folder / "p.ini"), QSettings.Format.IniFormat)
    window = MainWindow(state.folder, preferences, state.downloads, state.jobs, lambda: VOICES)
    window.show()
    until(lambda: window.dub_page.export.voices.count() == 2)
    yield window
    until(lambda: not window.dub_page.busy() and not state.downloads.busy())
    window.close()


def until(condition) -> None:
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        if app := QApplication.instance():
            app.processEvents()
        time.sleep(0.005)


def request_for(folder: Path, **options) -> JobRequest:
    return JobRequest(str(folder / "clip.mp4"), "1", DubOptions(), **options)


def test_job_pauses_for_review_then_renders_edited_lines(state) -> None:
    job = state.jobs.create(request_for(state.folder))
    until(lambda: job.state == "review")
    assert state.jobs.estimate_credits(job, None) == 2

    state.jobs.save_subtitles(job, ["Chào\nbạn", ""])
    assert state.jobs.subtitles(job) == [
        {"start": 0, "end": 1, "original": "你好", "text": "Chào bạn"}
    ]
    with pytest.raises(JobConflict, match="ít nhất một câu"):
        state.jobs.save_subtitles(job, [" "])

    state.jobs.render(job, JobRequest("ignored", None, DubOptions(original_volume=0.3)))
    until(lambda: job.state == "done")
    assert job.request.source.endswith("clip.mp4")
    assert state.rendered[0].original_volume == 0.3


def test_running_job_cannot_be_edited_and_can_be_cancelled(state) -> None:
    state.hold = threading.Event()
    job = state.jobs.create(request_for(state.folder, review=False))
    until(lambda: job.project is not None)

    with pytest.raises(JobConflict, match="đang chạy"):
        state.jobs.save_subtitles(job, ["a", "b"])
    state.jobs.request_cancel(job)
    state.hold.set()
    until(lambda: job.state == "cancelled")
    assert not (state.folder / "clip.vi.mp4").exists()


def test_failed_job_does_not_stop_the_queue(state) -> None:
    def download(*_args):
        raise VideoUnavailableError("gone")

    state.download = download
    failed = state.jobs.create(JobRequest("https://example.com/v", None, DubOptions()))
    after = state.jobs.create(request_for(state.folder))
    until(lambda: after.state == "review")
    assert failed.error == {"code": "VIDEO_UNAVAILABLE", "detail": "gone"}


# Download page


def test_shared_text_with_two_links_downloads_both(window, state) -> None:
    seen = []

    def download(url, folder, quality, progress, info):
        seen.append((url, quality))
        info({"title": f"Video {url[-1]}", "uploader": "An", "duration": 65})
        progress(ProgressEvent(ProgressStatus.DOWNLOADING, 50, 100, 2e6, 5))
        target = folder / f"{url[-1]}.mp4"
        target.write_bytes(b"x")
        return target

    state.download = download
    page = window.download_page
    page.quality.setCurrentIndex(2)
    page.link.setText("Xem nè https://v.douyin.com/a1, và https://www.tiktok.com/@x/video/2 !!")
    QTest.keyClick(page.link, Qt.Key.Key_Return)
    until(lambda: all(item.state == "done" for item in state.downloads.items()))
    page.refresh()

    assert sorted(seen) == [
        ("https://v.douyin.com/a1", "720"), ("https://www.tiktok.com/@x/video/2", "720"),
    ]
    assert page.link.text() == ""
    cards = {card.name.full_text(): card for card in page._cards.values()}
    assert set(cards) == {"Video 1", "Video 2"}
    assert cards["Video 1"].details.full_text().startswith("Douyin, An, 01:05")
    assert cards["Video 1"].status.full_text() == "Đã tải xong"

    cards["Video 2"].dub.click()
    assert window.pages.currentWidget() is window.dub_page
    assert window.dub_page.first.drop.path == state.folder / "2.mp4"


def test_download_shows_progress_and_can_be_stopped_and_retried(window, state) -> None:
    release, attempts = threading.Event(), []

    def download(_url, folder, _quality, progress, _info):
        attempts.append(1)
        progress(ProgressEvent(ProgressStatus.DOWNLOADING, 43, 100, 2.1e6, 5))
        release.wait(5)
        progress(ProgressEvent(ProgressStatus.DOWNLOADING, 60, 100, 2.1e6, 4))
        return folder / "clip.mp4"

    state.download = download
    page = window.download_page
    page.link.setText("https://www.tiktok.com/@x/video/1")
    page.download()
    until(lambda: page._cards and state.downloads.items()[0].eta == 5)
    card = next(iter(page._cards.values()))
    card.refresh()
    assert card.status.full_text() == "Đang tải 43%, 2,1 MB/s, còn 00:05"

    page.link.setText("https://www.tiktok.com/@x/video/1")
    page.download()
    assert "đang được tải rồi" in page.info.text() and len(page._cards) == 1

    card.stop.click()
    release.set()
    until(lambda: card.item.state == "cancelled")
    card.refresh()
    assert card.again.isVisibleTo(card) and not card.stop.isVisibleTo(card)
    card.again.click()
    until(lambda: card.item.state == "done")
    assert len(attempts) == 2


def test_download_error_is_explained(window, state) -> None:
    def download(*_args):
        raise VideoUnavailableError("status_self_see")

    state.download = download
    window.download_page.link.setText("https://www.douyin.com/video/1")
    window.download_page.download()
    until(lambda: state.downloads.items()[0].state == "error")
    window.download_page.refresh()
    card = next(iter(window.download_page._cards.values()))
    assert "riêng tư" in card.status.full_text()
    assert card.status.objectName() == "error_text"

    card.forget.click()
    assert window.download_page._cards == {}


@pytest.mark.parametrize(("text", "expected"), [("", "Dán link"), ("abc", "Chưa thấy link")])
def test_missing_link_is_explained(window, text: str, expected: str) -> None:
    window.download_page.link.setText(text)
    window.download_page.start.click()
    assert window.download_page.info.isVisible()
    assert window.download_page.info.text().startswith(expected)


# Vietsub page


def open_clip(window, state) -> None:
    window.show_page(1)
    window.dub_page.choose(state.folder / "clip.mp4")
    window.dub_page.first.start.click()
    until(lambda: window.dub_page.script.rowCount() == 2)


def test_file_becomes_an_exported_video(window, state) -> None:
    page = window.dub_page
    open_clip(window, state)
    assert page.currentIndex() == 1
    assert page.status.text().startswith("Đã dịch xong")
    assert page.note.text() == "Khoảng 2 credit"
    assert window.chip.text() == "ViBi: 33.011 credit"
    assert not page.open_result.isEnabled()
    assert state.requests[0].options.from_screen and state.requests[0].options.cover_original

    page.script.item(0, VIETNAMESE).setText("Chào cả nhà")
    assert "Chào cả nhà" in (state.folder / "clip.work" / "vi.srt").read_text(encoding="utf-8")
    page._follow(0.5)
    assert page.player._subtitle._text == "Chào cả nhà"
    assert page.player._subtitle._cover.left == 0.2
    page.export.cover.click()
    page._follow(0.5)
    assert page.player._subtitle._cover is None

    # Changing the first page must not change what is being edited.
    page.first.length.setCurrentIndex(1)
    page.export.volume.setValue(30)
    page.render_button.click()
    until(lambda: page.open_result.isEnabled())
    options = state.rendered[0]
    assert (options.original_volume, options.cover_original) == (0.3, False)
    assert options.preview_seconds == 60
    assert state.requests[-1].voice_id == "2"
    assert page.status.text() == "Đã xuất clip.vi.mp4"
    page.back.click()
    assert page.currentIndex() == 0


def test_emptied_line_is_removed_from_the_table(window, state) -> None:
    open_clip(window, state)
    script = window.dub_page.script
    script.item(0, VIETNAMESE).setText("")
    until(lambda: script.rowCount() == 1)
    assert script.item(0, VIETNAMESE).text() == "Tạm biệt"


def test_failed_link_can_be_retried(window, state) -> None:
    def download(*_args):
        raise VideoUnavailableError("gone")

    state.download = download
    page = window.dub_page
    page.first.drop.link.setText("https://www.tiktok.com/@a/video/1")
    page.start()
    until(lambda: page.info.isVisibleTo(page.widget(1)))
    assert page.info.text() == "Video đã bị xóa, để riêng tư hoặc bị chặn xem.\ngone"

    state.download = lambda *_args: state.folder / "clip.mp4"
    page.info._action.click()
    until(lambda: page.script.rowCount() == 2)


def test_missing_key_leads_to_settings(window, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(settings, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(settings, "USER_FILE", tmp_path / "user" / ".env")
    window.show_page(1)
    window.dub_page.reload_services()
    window.dub_page.first.info._action.click()
    assert window.pages.currentWidget() is window.settings_page

    card = window.settings_page.gemini
    card.field.setText(" new-key ")
    card.store.click()
    saved = tmp_path / "user" / ".env"
    assert saved.read_text() == "GEMINI_API_KEY=new-key\n"
    assert saved.stat().st_mode & 0o077 == 0
    assert card.field.text() == "" and card.state.text() == "Đã có key"
    assert window.dub_page.first.info.isHidden()


def test_saving_a_key_keeps_the_rest_of_the_file(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("VIBI_API_KEY", raising=False)
    monkeypatch.setattr(settings, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(settings, "USER_FILE", tmp_path / "user" / ".env")
    (tmp_path / ".env").write_text("# note\nVIBI_API_KEY=old\nOTHER=1\n")

    settings.save_setting("VIBI_API_KEY", "new")

    assert (tmp_path / ".env").read_text() == "# note\nVIBI_API_KEY=new\nOTHER=1\n"
    assert settings.read_setting("VIBI_API_KEY") == "new"
    with pytest.raises(ValueError):
        settings.save_setting("VIBI_API_KEY", "a\nEVIL=1")


# Window


def test_pane_collapses_on_narrow_windows_and_folder_is_remembered(window, state) -> None:
    window.resize(1200, 700)
    until(lambda: window.pane.width() == 240)
    window.resize(900, 700)
    until(lambda: window.pane.width() == 56)

    other = state.folder / "other"
    window.set_folder(other)
    assert state.jobs.output_dir == other
    assert window._preferences.value("folder") == str(other)
    assert window.settings_page.folder_card.detail.text() == str(other)


def test_accent_colors_are_readable() -> None:
    def luminance(token: str) -> float:
        value = TOKENS[token]
        parts = [int(value[start : start + 2], 16) / 255 for start in (1, 3, 5)]
        linear = [p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    for text, background in (
        ("text_on_accent", "accent"), ("text_on_accent", "accent_hover"),
        ("text_on_accent", "accent_pressed"), ("text_secondary", "bg_card"),
        ("text_tertiary", "bg_input"), ("critical", "critical_bg"), ("success", "success_bg"),
        ("accent_text", "fill_selected"),
    ):
        light, dark = sorted((luminance(text), luminance(background)), reverse=True)
        assert (light + 0.05) / (dark + 0.05) >= 4.5, (text, background)
