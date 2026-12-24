"""Local speech recognition through faster-whisper."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from video_downloader.dubbing.models import Segment, StatusCallback
from video_downloader.errors import DubbingError

INSTALL_HINT = "Run: python -m pip install -e '.[dub]'"


class Transcriber(Protocol):
    def transcribe(self, audio_path: Path, language: str | None) -> list[Segment]: ...


class WhisperTranscriber:
    """Transcribe on the CPU; the model is fetched from Hugging Face on first use."""

    def __init__(self, model: str = "small", status: StatusCallback | None = None) -> None:
        self._model = model
        self._status = status

    def transcribe(self, audio_path: Path, language: str | None) -> list[Segment]:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise DubbingError(f"faster-whisper is not installed. {INSTALL_HINT}") from exc

        try:
            model = WhisperModel(self._model, device="cpu", compute_type="int8")
            raw_segments, info = model.transcribe(
                str(audio_path), language=language, vad_filter=True
            )
            if self._status:
                self._status(f"Detected language: {info.language}")
            segments: list[Segment] = []
            last_percent = 0
            for raw in raw_segments:
                text = raw.text.strip()
                if text:
                    segments.append(Segment(raw.start, raw.end, text))
                percent = int(raw.end * 100 / info.duration) if info.duration else 0
                if self._status and percent >= last_percent + 10:
                    last_percent = percent
                    self._status(f"Transcribing: {min(percent, 100)}%")
        except Exception as exc:
            raise DubbingError(f"Speech recognition failed: {exc}") from exc
        return segments
