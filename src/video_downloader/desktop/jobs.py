"""Run dubbing jobs one after another and expose their progress to the desktop app."""

from __future__ import annotations

import queue
import re
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from video_downloader.downloader import DownloaderService
from video_downloader.dubbing.gemini import GeminiTranslator
from video_downloader.dubbing.models import Cover, Segment
from video_downloader.dubbing.pipeline import (
    DubbingPipeline,
    DubOptions,
    DubProject,
    clip_path,
    load_covers,
    load_segments,
    spoken_segments,
)
from video_downloader.dubbing.sense_voice import SenseVoiceTranscriber
from video_downloader.dubbing.speech import SpeechSynthesizer
from video_downloader.dubbing.subtitles import parse_srt, to_srt
from video_downloader.dubbing.transcriber import WhisperTranscriber
from video_downloader.dubbing.vibi import VibiSpeechSynthesizer, load_config
from video_downloader.errors import VideoDownloaderError
from video_downloader.progress import ProgressEvent, ProgressStatus

IDLE_STATES = {"review", "done", "error", "cancelled"}
CHARACTERS_PER_CREDIT = 100  # Measured with CapCut voices; every line costs at least one.

# (message prefix, phase shown in the interface)
_PHASES = (
    ("Extracting audio", "listen"),
    ("Recognizing speech", "listen"),
    ("Downloading model", "listen"),
    ("Transcribing", "listen"),
    ("Reading text", "listen"),
    ("Translating", "translate"),
    ("Creating Vietnamese voice", "voice"),
    ("Voice:", "voice"),
    ("Rendering", "render"),
)


class JobCancelled(BaseException):
    """Unwind a running job; not an ``Exception`` so that no stage turns it into an error."""


class JobConflict(Exception):
    """The requested action does not fit the current state of the job."""


@dataclass(frozen=True, slots=True)
class JobRequest:
    source: str
    voice_id: str | None
    options: DubOptions
    engine: str = "sensevoice"
    review: bool = True


@dataclass(slots=True)
class Job:
    request: JobRequest
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    state: str = "queued"
    phase: str = "download"
    percent: int | None = None
    error: dict[str, str] | None = None
    video: Path | None = None
    project: DubProject | None = None
    cancel: bool = False


PipelineFactory = Callable[[JobRequest, Callable[[str], None]], DubbingPipeline]


def capcut_synthesizer(
    voice_id: str | None, status: Callable[[str], None] | None = None
) -> VibiSpeechSynthesizer:
    """Use the chosen CapCut voice, or the one configured in ``.env``."""
    config = load_config()
    if voice_id:
        config = replace(
            config, provider="capcut", model="capcut", language="vi", voice_id=voice_id
        )
    return VibiSpeechSynthesizer(config, status=status)


def create_pipeline(request: JobRequest, status: Callable[[str], None]) -> DubbingPipeline:
    synthesizer: SpeechSynthesizer = capcut_synthesizer(request.voice_id, status)
    transcriber = (
        WhisperTranscriber(status=status)
        if request.engine == "whisper"
        else SenseVoiceTranscriber(status)
    )
    return DubbingPipeline(transcriber, GeminiTranslator(), synthesizer, status)


class JobManager:
    def __init__(
        self,
        output_dir: Path,
        pipeline_factory: PipelineFactory = create_pipeline,
        service_factory: Callable[..., Any] = DownloaderService,
        voice_name: Callable[[str | None], str] = lambda voice: capcut_synthesizer(voice).voice_id,
    ) -> None:
        self.output_dir = output_dir
        self._pipeline_factory = pipeline_factory
        self._service_factory = service_factory
        self._voice_name = voice_name
        self._jobs: dict[str, Job] = {}
        self._lock = threading.RLock()
        self._queue: queue.Queue[tuple[Job, bool]] = queue.Queue()
        threading.Thread(target=self._work, name="dubbing", daemon=True).start()

    def create(self, request: JobRequest) -> Job:
        job = Job(request)
        with self._lock:
            self._jobs[job.id] = job
        self._queue.put((job, False))
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def latest(self) -> Job | None:
        with self._lock:
            return next(reversed(self._jobs.values()), None)

    def render(self, job: Job, request: JobRequest) -> None:
        """Create the voice and the video, using the current subtitles and new settings."""
        with self._lock:
            self._require_editable(job)
            job.request = replace(request, source=job.request.source)
            job.state, job.phase, job.percent = "queued", "voice", None
            job.error, job.cancel = None, False
        self._queue.put((job, True))

    def request_cancel(self, job: Job) -> None:
        with self._lock:
            if job.state in IDLE_STATES:
                raise JobConflict("Việc này không còn chạy.")
            job.cancel = True

    def subtitles(self, job: Job) -> list[dict[str, Any]]:
        if job.project is None or not job.project.subtitles.is_file():
            return []
        originals: dict[int, str] = {}
        if job.project.original_subtitles.is_file():
            content = job.project.original_subtitles.read_text(encoding="utf-8")
            originals = {round(item.start * 1000): item.text for item in parse_srt(content)}
        return [
            {
                "start": item.start,
                "end": item.end,
                "original": originals.get(round(item.start * 1000), ""),
                "text": item.text,
            }
            for item in load_segments(job.project)
        ]

    def covers(self, job: Job) -> list[Cover]:
        """Return the known positions of the original subtitles, for the preview."""
        return load_covers(job.project) if job.project else []

    def save_subtitles(self, job: Job, texts: list[str]) -> None:
        with self._lock:
            project = self._require_editable(job)
            segments = load_segments(project)
            if len(texts) != len(segments):
                raise JobConflict("Phụ đề đã thay đổi bên ngoài app. Bấm Bắt đầu để mở lại.")
            edited = [
                Segment(item.start, item.end, " ".join(text.split()))
                for item, text in zip(segments, texts, strict=True)
            ]
            kept = [item for item in edited if item.text]
            if not kept:
                raise JobConflict("Cần giữ lại ít nhất một câu.")
            partial = project.subtitles.with_suffix(".tmp")
            partial.write_text(to_srt(kept), encoding="utf-8")
            partial.replace(project.subtitles)

    def estimate_credits(self, job: Job, voice_id: str | None) -> int:
        """Estimate the cost of the lines that this voice has not read yet."""
        if job.project is None or not job.project.subtitles.is_file():
            return 0
        name = self._voice_name(voice_id)
        texts = {
            item.text
            for item in spoken_segments(load_segments(job.project))
            if not clip_path(job.project.work_dir, name, item.text).is_file()
        }
        return sum(-(-len(text) // CHARACTERS_PER_CREDIT) for text in texts)

    @staticmethod
    def _require_editable(job: Job) -> DubProject:
        if job.state not in IDLE_STATES:
            raise JobConflict("Việc này đang chạy. Đợi xong hoặc bấm Dừng trước.")
        if job.project is None or not job.project.subtitles.is_file():
            raise JobConflict("Video này chưa có phụ đề.")
        return job.project

    def _work(self) -> None:
        while True:
            job, render_only = self._queue.get()
            try:
                self._check_cancel(job)
                job.state = "running"
                self._run(job, render_only)
            except JobCancelled:
                job.state = "cancelled"
            except VideoDownloaderError as exc:
                job.error = {"code": exc.code.value, "detail": str(exc)}
                job.state = "error"
            except Exception as exc:
                job.error = {"code": "UNKNOWN_ERROR", "detail": f"{type(exc).__name__}: {exc}"}
                job.state = "error"

    def _run(self, job: Job, render_only: bool) -> None:
        def status(message: str) -> None:
            self._check_cancel(job)
            for prefix, phase in _PHASES:
                if message.startswith(prefix):
                    job.phase, job.percent = phase, _percent(message)
                    return

        def progress(event: ProgressEvent) -> None:
            self._check_cancel(job)
            if event.status is ProgressStatus.DOWNLOADING and event.percent is not None:
                job.percent = round(event.percent)

        if not render_only:
            job.video = Path(job.request.source)
            if not job.video.is_file():
                service = self._service_factory(progress_callback=progress)
                job.video = service.download(job.request.source, self.output_dir, None, "best")
        pipeline = self._pipeline_factory(job.request, status)
        if not render_only:
            assert job.video is not None
            job.phase, job.percent = "listen", None
            job.project = pipeline.prepare(job.video, self.output_dir, job.request.options)
            self._check_cancel(job)
            if job.request.review:
                job.phase, job.percent, job.state = "review", None, "review"
                return
        assert job.project is not None
        pipeline.render(job.project, job.request.options)
        job.phase, job.percent, job.state = "done", None, "done"

    @staticmethod
    def _check_cancel(job: Job) -> None:
        if job.cancel:
            raise JobCancelled


def _percent(message: str) -> int | None:
    if match := re.search(r"(\d+)%", message):
        return min(100, int(match[1]))
    if match := re.search(r"(\d+)/(\d+)", message):
        return int(match[1]) * 100 // max(1, int(match[2]))
    return None
