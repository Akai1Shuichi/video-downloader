"""Orchestrate transcription, translation, speech synthesis, and rendering."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import astuple, dataclass
from pathlib import Path

from video_downloader.dubbing import media
from video_downloader.dubbing.models import (
    Cover,
    Placement,
    ScreenScan,
    Segment,
    StatusCallback,
)
from video_downloader.dubbing.screen_text import ScreenReader, SubtitleScreenReader
from video_downloader.dubbing.speech import SpeechSynthesizer
from video_downloader.dubbing.subtitles import parse_srt, subtitle_times, to_ass, to_srt
from video_downloader.dubbing.timeline import plan_timeline
from video_downloader.dubbing.transcriber import Transcriber
from video_downloader.dubbing.translator import Translator
from video_downloader.errors import DubbingError


@dataclass(frozen=True, slots=True)
class DubOptions:
    language: str | None = None
    add_voice: bool = True
    add_subtitles: bool = True
    original_volume: float = 0.12
    preview_seconds: float | None = None
    redo: bool = False
    from_screen: bool = False
    """Read subtitles in the picture instead of listening to the speech."""
    cover_original: bool = False
    """Blur the subtitles that are already in the picture."""


@dataclass(frozen=True, slots=True)
class DubResult:
    video: Path
    subtitles: Path


@dataclass(frozen=True, slots=True)
class DubProject:
    """One video with translated subtitles that are ready to be corrected or rendered."""

    video: Path
    info: media.VideoInfo
    duration: float
    work_dir: Path
    target: Path

    @property
    def subtitles(self) -> Path:
        return self.work_dir / "vi.srt"

    @property
    def original_subtitles(self) -> Path:
        return self.work_dir / "original.srt"

    @property
    def covers(self) -> Path:
        return self.work_dir / "covers.json"


class DubbingPipeline:
    """Turn one local video into a Vietnamese version.

    Intermediate files stay in a work directory. An existing ``vi.srt`` is reused, so a
    translation can be corrected by hand and rendered again.
    """

    def __init__(
        self,
        transcriber: Transcriber,
        translator: Translator,
        synthesizer: SpeechSynthesizer,
        status: StatusCallback | None = None,
        screen_reader: ScreenReader | None = None,
    ) -> None:
        self._screen_reader = screen_reader
        self._transcriber = transcriber
        self._translator = translator
        self._synthesizer = synthesizer
        self._status = status

    def run(self, video: Path, output_dir: Path, options: DubOptions) -> DubResult:
        return self.render(self.prepare(video, output_dir, options), options)

    def prepare(self, video: Path, output_dir: Path, options: DubOptions) -> DubProject:
        """Find and translate the lines unless ``vi.srt`` already exists."""
        info = media.inspect_video(video)
        duration = info.duration
        suffix = ""
        if options.preview_seconds and options.preview_seconds < duration:
            duration = options.preview_seconds
            suffix = f".preview{duration:g}"
        if options.from_screen:
            # Kept apart from the lines that were recognized by listening.
            suffix += ".ocr"
        output_dir.mkdir(parents=True, exist_ok=True)
        work_dir = output_dir / f"{video.stem}{suffix}.work"
        if options.redo and work_dir.exists():
            shutil.rmtree(work_dir)
        work_dir.mkdir(exist_ok=True)
        project = DubProject(
            video, info, duration, work_dir, output_dir / f"{video.stem}{suffix}.vi.mp4"
        )

        if project.subtitles.is_file():
            self._report(f"Using existing subtitles: {project.subtitles}")
        else:
            self._create_subtitles(project, options)
        return project

    def render(self, project: DubProject, options: DubOptions) -> DubResult:
        """Create the voice for the current subtitles and write the final video."""
        segments = load_segments(project)
        if not segments:
            raise DubbingError(f"No subtitle lines found in: {project.subtitles}")

        voice_track: Path | None = None
        timed = segments
        if options.add_voice:
            segments, clips, placements = self._create_voice(segments, project.work_dir)
            voice_track = project.work_dir / "voice.wav"
            media.build_voice_track(clips, placements, voice_track, project.duration)
            timed = subtitle_times(segments, placements)

        covers = self._find_covers(project) if options.cover_original else []
        subtitle_name: str | None = None
        if options.add_subtitles:
            subtitle_name = "vi.ass"
            middles = sorted((item.top + item.bottom) / 2 for item in covers)
            middle = middles[len(middles) // 2] if middles else None
            (project.work_dir / subtitle_name).write_text(
                to_ass(timed, project.info.width, project.info.height, middle), encoding="utf-8"
            )

        self._report("Rendering final video...")
        media.render_video(
            project.video, project.target, project.work_dir, project.duration, subtitle_name,
            voice_track, options.original_volume, project.info.has_audio, covers,
        )
        return DubResult(project.target.resolve(), project.subtitles.resolve())

    def _create_subtitles(self, project: DubProject, options: DubOptions) -> None:
        source_path, srt_path = project.original_subtitles, project.subtitles
        if source_path.is_file():
            # A previous run got this far but could not translate.
            source = parse_srt(source_path.read_text(encoding="utf-8"))
        else:
            find = self._read_screen if options.from_screen else self._listen
            source = find(project, options)
            source_path.write_text(to_srt(source), encoding="utf-8")

        self._report(f"Translating {len(source)} lines to Vietnamese...")
        translated = self._translator.translate([item.text for item in source])
        if len(translated) != len(source):
            raise DubbingError("The translator returned a different number of lines.")
        lines = [
            Segment(item.start, item.end, text)
            for item, text in zip(source, translated, strict=True)
        ]
        srt_path.write_text(to_srt(lines), encoding="utf-8")

    def _listen(self, project: DubProject, options: DubOptions) -> list[Segment]:
        if not project.info.has_audio:
            raise DubbingError("The video has no audio to transcribe.")
        audio_path = project.work_dir / "audio.wav"
        self._report("Extracting audio...")
        media.extract_audio(project.video, audio_path, project.duration)
        self._report("Recognizing speech (the first run downloads the model)...")
        source = self._transcriber.transcribe(audio_path, options.language)
        if not source:
            raise DubbingError("No speech was recognized in the video.")
        return source

    def _read_screen(self, project: DubProject, _options: DubOptions) -> list[Segment]:
        source = self._scan(project).segments
        if not source:
            raise DubbingError("No subtitles were found in the lower half of the picture.")
        return source

    def _find_covers(self, project: DubProject) -> list[Cover]:
        if project.covers.is_file():
            return load_covers(project)
        return self._scan(project).covers

    def _scan(self, project: DubProject) -> ScreenScan:
        reader = self._screen_reader or SubtitleScreenReader(self._status)
        self._report("Reading text on screen...")
        scan = reader.scan(project.video, project.duration)
        project.covers.write_text(
            json.dumps([astuple(item) for item in scan.covers]), encoding="utf-8"
        )
        return scan

    def _create_voice(
        self, segments: list[Segment], work_dir: Path
    ) -> tuple[list[Segment], list[Path], list[Placement]]:
        spoken = spoken_segments(segments)
        if not spoken:
            raise DubbingError("The subtitles contain no text that can be spoken.")
        voice_dir = work_dir / "voice"
        voice_dir.mkdir(exist_ok=True)
        voice_id = self._synthesizer.voice_id
        clips = [clip_path(work_dir, voice_id, item.text) for item in spoken]
        jobs = {
            clip: item.text for item, clip in zip(spoken, clips, strict=True) if not clip.is_file()
        }
        if jobs:
            self._report(f"Creating Vietnamese voice for {len(jobs)} lines ({voice_id})...")
            self._synthesizer.synthesize([(text, clip) for clip, text in jobs.items()])
        trimmed = [clip.with_suffix(".wav") for clip in clips]
        durations = [
            media.trim_silence(clip, wav) for clip, wav in zip(clips, trimmed, strict=True)
        ]
        return spoken, trimmed, plan_timeline(spoken, durations)

    def _report(self, message: str) -> None:
        if self._status:
            self._status(message)


def load_segments(project: DubProject) -> list[Segment]:
    segments = parse_srt(project.subtitles.read_text(encoding="utf-8"))
    return [item for item in segments if item.start < project.duration]


def load_covers(project: DubProject) -> list[Cover]:
    if not project.covers.is_file():
        return []
    return [Cover(*values) for values in json.loads(project.covers.read_text(encoding="utf-8"))]


def spoken_segments(segments: list[Segment]) -> list[Segment]:
    """Drop lines without letters or digits (for example "..."), which produce no speech."""
    return [item for item in segments if any(char.isalnum() for char in item.text)]


def clip_path(work_dir: Path, voice_id: str, text: str) -> Path:
    """Name clips by content so edited lines are re-recorded and the rest are reused."""
    key = hashlib.sha256(f"{voice_id}\n{text}".encode()).hexdigest()[:20]
    return work_dir / "voice" / f"{key}.clip"
