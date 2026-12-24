"""Offline tests for the dubbing pipeline; FFmpeg runs for real on generated media."""

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from video_downloader.cli import app
from video_downloader.dubbing import media
from video_downloader.dubbing.model_store import ModelFile, ensure_model
from video_downloader.dubbing.models import Cover, Placement, ScreenScan, Segment
from video_downloader.dubbing.pipeline import DubbingPipeline, DubOptions
from video_downloader.dubbing.sense_voice import SenseVoiceTranscriber
from video_downloader.dubbing.subtitles import parse_srt, subtitle_times, to_ass, to_srt
from video_downloader.dubbing.timeline import plan_timeline
from video_downloader.dubbing.translator import GoogleFreeTranslator, split_batches
from video_downloader.errors import DubbingError

needs_ffmpeg = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg is not installed"
)


def test_timeline_keeps_short_lines_at_original_time() -> None:
    result = plan_timeline([Segment(1, 2, "a"), Segment(4, 5, "b")], [1.5, 0.5])

    assert result == [Placement(1, 2.5, 1.0), Placement(4, 4.5, 1.0)]


def test_timeline_speeds_up_then_pushes_back_without_overlap() -> None:
    segments = [Segment(0, 2, "a"), Segment(2, 4, "b"), Segment(10, 11, "c")]

    result = plan_timeline(segments, [6.0, 1.0, 1.0], max_tempo=1.5)

    assert result[0] == Placement(0, 4.0, 1.5)
    assert result[1].start == 4.0
    assert result[2].start == 10


def test_srt_round_trip_and_hand_edits() -> None:
    segments = [Segment(0.5, 1.25, "Xin chào"), Segment(3661.001, 3662, "Tạm biệt")]
    assert parse_srt(to_srt(segments)) == segments

    edited = "\ufeff1\r\n00:00:01,000 --> 00:00:02,000\r\nDòng một\r\ndòng hai\r\n"
    assert parse_srt(edited) == [Segment(1, 2, "Dòng một dòng hai")]
    with pytest.raises(DubbingError):
        parse_srt("không phải phụ đề")


def test_subtitles_follow_voice_and_escape_ass_tags() -> None:
    segments = [Segment(0, 2, "a"), Segment(2, 4, "b")]
    timed = subtitle_times(segments, [Placement(0, 2.5, 1.5), Placement(2.5, 3, 1)])

    assert [(item.start, item.end) for item in timed] == [(0, 2.5), (2.5, 4)]
    assert "(\\" not in to_ass([Segment(0, 1, r"{\b1}x")], 1080, 1920)
    assert "PlayResY: 1920" in to_ass(timed, 1080, 1920)


def test_translator_batches_and_falls_back_when_lines_are_merged() -> None:
    calls: list[str] = []

    def merge_lines(text: str) -> str:
        calls.append(text)
        return text.replace("\n", " ").upper()

    assert split_batches(["aa", "bb", "cc"], 5) == [["aa", "bb"], ["cc"]]
    assert GoogleFreeTranslator(merge_lines).translate(["a", "b"]) == ["A", "B"]
    assert calls == ["a\nb", "a", "b"]


def test_translator_retries_then_reports_failure() -> None:
    delays: list[float] = []

    def fail(_text: str) -> str:
        raise RuntimeError("blocked")

    with pytest.raises(DubbingError, match="blocked"):
        GoogleFreeTranslator(fail, sleeper=delays.append).translate(["a"])
    assert delays == [2.0, 4.0]


def test_blocked_google_is_reported_without_retrying() -> None:
    class TooManyRequests(Exception):
        pass

    def fail(_text: str) -> str:
        raise TooManyRequests

    delays: list[float] = []
    with pytest.raises(DubbingError, match="blocking requests"):
        GoogleFreeTranslator(fail, sleeper=delays.append).translate(["a"])
    assert delays == []


def test_sense_voice_rejects_unsupported_language(tmp_path: Path) -> None:
    with pytest.raises(DubbingError, match="--engine whisper"):
        SenseVoiceTranscriber().transcribe(tmp_path / "audio.wav", "th")


def test_model_with_wrong_checksum_is_not_kept(tmp_path: Path) -> None:
    source = tmp_path / "source.bin"
    source.write_bytes(b"model")
    good = hashlib.sha256(b"model").hexdigest()

    with pytest.raises(DubbingError, match="corrupted"):
        ensure_model(ModelFile("bad", source.as_uri(), "0" * 64, 1), tmp_path / "models")
    assert list((tmp_path / "models").iterdir()) == []
    path = ensure_model(ModelFile("good", source.as_uri(), good, 1), tmp_path / "models")
    assert path.read_bytes() == b"model"


class FakeTranscriber:
    calls = 0

    def transcribe(self, audio_path: Path, language: str | None) -> list[Segment]:
        assert audio_path.is_file()
        self.calls += 1
        return [Segment(0.5, 1.5, "你好"), Segment(1.5, 2.5, "再见"), Segment(2.6, 2.8, "...")]


class FakeTranslator:
    def translate(self, lines: list[str]) -> list[str]:
        return ["Xin chào", "Tạm biệt", "..."][: len(lines)]


class FakeSynthesizer:
    voice_id = "fake"

    def __init__(self) -> None:
        self.texts: list[str] = []

    def synthesize(self, jobs: list[tuple[str, Path]]) -> None:
        for text, path in jobs:
            self.texts.append(text)
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=440:duration=1.2",
                 "-f", "wav", str(path)],
                check=True,
            )


@pytest.fixture
def sample_video(tmp_path: Path) -> Path:
    # Spaces, quotes and brackets are common in downloaded titles.
    path = tmp_path / "it's a clip, [id 1].mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:size=270x480:rate=10",
         "-f", "lavfi", "-i", "sine=200", "-t", "4", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return path


@needs_ffmpeg
def test_pipeline_renders_and_reuses_edited_subtitles(sample_video: Path, tmp_path: Path) -> None:
    transcriber, synthesizer = FakeTranscriber(), FakeSynthesizer()
    pipeline = DubbingPipeline(transcriber, FakeTranslator(), synthesizer)
    output = tmp_path / "out dir"

    result = pipeline.run(sample_video, output, DubOptions())

    info = media.inspect_video(result.video)
    assert (info.width, info.height, info.has_audio) == (270, 480, True)
    assert info.duration == pytest.approx(4, abs=0.15)
    assert synthesizer.texts == ["Xin chào", "Tạm biệt"]
    assert not list(output.glob("*.partial*"))

    srt = result.subtitles.read_text(encoding="utf-8")
    result.subtitles.write_text(srt.replace("Tạm biệt", "Hẹn gặp lại"), encoding="utf-8")
    pipeline.run(sample_video, output, DubOptions())

    assert transcriber.calls == 1
    assert synthesizer.texts == ["Xin chào", "Tạm biệt", "Hẹn gặp lại"]


@needs_ffmpeg
def test_screen_text_is_kept_apart_from_speech(sample_video: Path, tmp_path: Path) -> None:
    class FakeReader:
        def scan(self, video: Path, duration: float) -> ScreenScan:
            assert video == sample_video and duration == pytest.approx(4, abs=0.15)
            return ScreenScan([Segment(0, 1, "你好")], [])

    transcriber = FakeTranscriber()
    pipeline = DubbingPipeline(
        transcriber, FakeTranslator(), FakeSynthesizer(), screen_reader=FakeReader()
    )
    speech = pipeline.run(sample_video, tmp_path, DubOptions())
    screen = pipeline.run(sample_video, tmp_path, DubOptions(from_screen=True))

    assert transcriber.calls == 1
    assert speech.video != screen.video and speech.video.is_file()
    assert screen.video.name.endswith(".ocr.vi.mp4")
    assert "Xin chào" in screen.subtitles.read_text(encoding="utf-8")


@needs_ffmpeg
def test_original_text_is_hidden_only_where_and_while_it_is_shown(tmp_path: Path) -> None:
    video = tmp_path / "bright.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:size=200x100:rate=10",
         "-vf", "drawbox=x=60:y=70:w=80:h=10:color=white:t=fill", "-t", "4",
         "-pix_fmt", "yuv420p", str(video)],
        check=True,
    )
    target = tmp_path / "covered.mp4"
    media.render_video(
        video, target, tmp_path, 4, None, None, 0.0, False,
        [Cover(1, 3, 0.25, 0.65, 0.75, 0.85)],
    )

    def brightest(second: float, area: str = "crop=200:40:0:60") -> int:
        frame = subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", str(second), "-i", str(target), "-frames:v", "1",
             "-vf", area, "-f", "rawvideo", "-pix_fmt", "gray", "-"],
            check=True, capture_output=True,
        ).stdout
        return max(frame)

    assert brightest(0.5) > 230 and brightest(3.5) > 230
    assert brightest(2) < 170


def test_translation_sits_on_the_covered_line() -> None:
    line = [Segment(0, 1, "a")]
    usual = to_ass(line, 800, 480).split("Style: Default")[1].split("\n")[0].split(",")[-2]
    moved = to_ass(line, 800, 480, middle=0.8).split("Style: Default")[1].split("\n")[0]
    assert int(usual) == 29
    assert int(moved.split(",")[-2]) == round(480 * 0.2 - 26 * 0.6)


@needs_ffmpeg
def test_failed_translation_does_not_repeat_recognition(
    sample_video: Path, tmp_path: Path
) -> None:
    class BlockedTranslator:
        def translate(self, lines: list[str]) -> list[str]:
            raise DubbingError("blocked")

    transcriber = FakeTranscriber()
    with pytest.raises(DubbingError, match="blocked"):
        DubbingPipeline(transcriber, BlockedTranslator(), FakeSynthesizer()).run(
            sample_video, tmp_path, DubOptions()
        )
    DubbingPipeline(transcriber, FakeTranslator(), FakeSynthesizer()).run(
        sample_video, tmp_path, DubOptions()
    )

    assert transcriber.calls == 1


@needs_ffmpeg
def test_preview_shortens_output_and_keeps_full_run_separate(
    sample_video: Path, tmp_path: Path
) -> None:
    pipeline = DubbingPipeline(FakeTranscriber(), FakeTranslator(), FakeSynthesizer())

    result = pipeline.run(sample_video, tmp_path, DubOptions(preview_seconds=2, original_volume=0))

    assert result.video.name.endswith(".preview2.vi.mp4")
    assert media.inspect_video(result.video).duration == pytest.approx(2, abs=0.15)


def test_dub_command_downloads_urls_then_runs_pipeline(monkeypatch, tmp_path: Path) -> None:
    downloaded = tmp_path / "video.mp4"
    seen: list[object] = []

    class FakeService:
        def __init__(self, **_kwargs) -> None:
            pass

        def download(self, url: str, output: Path, filename: str | None, quality: str) -> Path:
            seen.append((url, output, filename, quality))
            return downloaded

    def fail(_self, video: Path, _output: Path, options: DubOptions) -> None:
        seen.append((video, _self._synthesizer.voice_id, options.add_voice))
        raise DubbingError("no speech")

    monkeypatch.setattr("video_downloader.cli.DownloaderService", FakeService)
    monkeypatch.setattr(DubbingPipeline, "run", fail)

    result = CliRunner().invoke(
        app,
        ["dub", "https://example.com/v", "-o", str(tmp_path), "--voice", "male", "--tts", "edge"],
    )

    assert result.exit_code == 11
    assert "DUBBING_ERROR" in result.output
    assert seen == [
        ("https://example.com/v", tmp_path, None, "best"),
        (downloaded, "vi-VN-NamMinhNeural", True),
    ]
