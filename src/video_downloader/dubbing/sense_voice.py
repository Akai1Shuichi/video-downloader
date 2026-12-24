"""Local speech recognition for Chinese and neighbouring languages through SenseVoice."""

from __future__ import annotations

import wave
from pathlib import Path

from video_downloader.dubbing.model_store import ModelFile, ensure_model
from video_downloader.dubbing.models import Segment, StatusCallback
from video_downloader.dubbing.transcriber import INSTALL_HINT
from video_downloader.errors import DubbingError

LANGUAGES = ("zh", "yue", "en", "ja", "ko")
SAMPLE_RATE = 16_000
VAD_WINDOW = 512
MAX_LINE_SECONDS = 8.0

_REPOSITORY = (
    "https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
    "/resolve/2365baeacb507f821a0c8120fcee3d484dba7a07"
)
RECOGNIZER = ModelFile(
    "sense-voice-small-int8.onnx",
    f"{_REPOSITORY}/model.int8.onnx",
    "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
    239,
)
TOKENS = ModelFile(
    "sense-voice-tokens.txt",
    f"{_REPOSITORY}/tokens.txt",
    "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
    1,
)
VOICE_DETECTOR = ModelFile(
    "silero_vad.onnx",
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx",
    "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6",
    1,
)


class SenseVoiceTranscriber:
    """Find speech with Silero VAD, then recognize every spoken part on the CPU."""

    def __init__(self, status: StatusCallback | None = None, threads: int = 4) -> None:
        self._status = status
        self._threads = threads

    def transcribe(self, audio_path: Path, language: str | None) -> list[Segment]:
        if language is not None and language not in LANGUAGES:
            raise DubbingError(
                f"SenseVoice does not support '{language}' (only {', '.join(LANGUAGES)}). "
                "Use --engine whisper."
            )
        try:
            import numpy
            import sherpa_onnx
        except ImportError as exc:
            raise DubbingError(f"sherpa-onnx is not installed. {INSTALL_HINT}") from exc

        paths = [
            str(ensure_model(item, status=self._status))
            for item in (RECOGNIZER, TOKENS, VOICE_DETECTOR)
        ]
        try:
            recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=paths[0],
                tokens=paths[1],
                num_threads=self._threads,
                language=language or "auto",
                use_itn=True,
            )
            config = sherpa_onnx.VadModelConfig()
            config.silero_vad.model = paths[2]
            config.silero_vad.min_silence_duration = 0.3
            config.silero_vad.max_speech_duration = MAX_LINE_SECONDS
            config.sample_rate = SAMPLE_RATE
            detector = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60)
        except Exception as exc:
            raise DubbingError(f"Could not start SenseVoice: {exc}") from exc

        segments: list[Segment] = []

        def recognize_ready() -> None:
            while not detector.empty():
                speech = detector.front
                stream = recognizer.create_stream()
                stream.accept_waveform(SAMPLE_RATE, speech.samples)
                recognizer.decode_stream(stream)
                text = stream.result.text.strip()
                if any(char.isalnum() for char in text):
                    start = speech.start / SAMPLE_RATE
                    end = start + len(speech.samples) / SAMPLE_RATE
                    segments.append(Segment(start, end, text))
                detector.pop()

        with wave.open(str(audio_path), "rb") as audio:
            total = audio.getnframes()
            position = 0
            reported = 0
            while data := audio.readframes(VAD_WINDOW):
                samples = numpy.frombuffer(data, dtype=numpy.int16).astype(numpy.float32) / 32768
                detector.accept_waveform(samples)
                recognize_ready()
                position += len(samples)
                percent = position * 100 // total
                if self._status and percent >= reported + 10:
                    reported = percent
                    self._status(f"Transcribing: {percent}%")
        detector.flush()
        recognize_ready()
        return segments
