"""Vietnamese speech through the ViBi API: create a task, wait for it, download the audio."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Any, Protocol

from video_downloader.dubbing.models import StatusCallback
from video_downloader.dubbing.settings import read_setting
from video_downloader.dubbing.speech import incomplete_voice_error
from video_downloader.errors import DubbingError

KEY_NAME = "VIBI_API_KEY"
CONCURRENT_TASKS = 4
MAX_ATTEMPTS = 4
POLL_SECONDS = 1.5
TASK_TIMEOUT_SECONDS = 180
BUSY_STATUS = {429, 500, 502, 503, 504}
ACCOUNT_STATUS = {401, 402, 403}


@dataclass(frozen=True, slots=True)
class VibiConfig:
    api_key: str
    base_url: str = "https://api.vibi.pro"
    voice_id: str = "3cdd432e-b4f5-44f6-a753-c032bc903d52"
    provider: str = "minimax"
    model: str = "speech-2.8-hd"
    language: str = "Vietnamese"


def load_config() -> VibiConfig:
    """Read the same variable names as the ViBi integration of the remotion project."""
    defaults = VibiConfig(api_key="")
    provider = read_setting("DEFAULT_VIBI_PROVIDER", defaults.provider).lower()
    base_url = read_setting("VIBI_API_BASE", defaults.base_url).rstrip("/")
    if not base_url.startswith("https://"):
        raise DubbingError("VIBI_API_BASE must start with https://.")
    return VibiConfig(
        api_key=read_setting(KEY_NAME),
        base_url=base_url,
        voice_id=read_setting("DEFAULT_VIBI_VOICE_ID", defaults.voice_id),
        provider=provider,
        model=read_setting("DEFAULT_VIBI_MODEL", defaults.model),
        language=read_setting(
            "DEFAULT_VIBI_LANGUAGE", "Vietnamese" if provider == "minimax" else "vi"
        ),
    )


class VibiHttpError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class Transport(Protocol):
    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any: ...

    def download(self, url: str) -> bytes: ...


class HttpTransport:
    def __init__(self, config: VibiConfig) -> None:
        self._config = config

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        request = urllib.request.Request(
            f"{self._config.base_url}{path}",
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "xi-api-key": self._config.api_key,
                "Content-Type": "application/json",
                "User-Agent": "video-downloader/0.1",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            raise VibiHttpError(exc.code, _error_message(exc.read())) from None

    def download(self, url: str) -> bytes:
        if not url.startswith("https://"):
            raise ValueError("the audio address is not https")
        # The file is hosted elsewhere, so the API key is not sent.
        request = urllib.request.Request(url, headers={"User-Agent": "video-downloader/0.1"})
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()


def list_capcut_voices(transport: Transport, language: str = "vi") -> list[dict[str, str]]:
    """Return the CapCut voices, which cost far fewer credits than the other providers."""
    query = urllib.parse.urlencode({"page": 1, "page_size": 50, "language": language})
    reply = transport.call("GET", f"/v1/capcut/system-voices?{query}")
    return [
        {"id": str(item["voice_id"]), "name": str(item.get("name") or item["voice_id"])}
        for item in reply.get("voice_list") or []
        if item.get("voice_id")
    ]


class VibiSpeechSynthesizer:
    """Read several lines at the same time, one ViBi task per line."""

    def __init__(
        self,
        config: VibiConfig | None = None,
        transport: Transport | None = None,
        status: StatusCallback | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config or load_config()
        self._transport = transport or HttpTransport(self._config)
        self._status = status
        self._sleeper = sleeper
        self._clock = clock
        self.voice_id = "/".join(
            ("vibi", self._config.provider, self._config.model, self._config.voice_id)
        )

    def synthesize(self, jobs: list[tuple[str, Path]]) -> None:
        if not self._config.api_key:
            raise DubbingError(
                f"No ViBi API key. Put {KEY_NAME}=<key> in the .env file of the project, "
                "or use --tts gemini or --tts edge."
            )
        stop = Event()

        def run(job: tuple[str, Path]) -> Exception | None:
            text, path = job
            if stop.is_set():
                return DubbingError("Skipped.")
            try:
                audio = self._create_audio(text)
            except VibiHttpError as exc:
                if exc.status in ACCOUNT_STATUS:
                    stop.set()
                return DubbingError(_explain(exc))
            except (DubbingError, OSError, ValueError) as exc:
                return exc
            partial = path.with_suffix(".tmp")
            partial.write_bytes(audio)
            partial.replace(path)
            return None

        failures: list[Exception] = []
        with ThreadPoolExecutor(CONCURRENT_TASKS) as pool:
            try:
                for number, error in enumerate(pool.map(run, jobs), start=1):
                    if error:
                        failures.append(error)
                    if self._status and number % 5 == 0:
                        self._status(f"Voice: {number}/{len(jobs)} lines")
            except BaseException:
                # Cancelled: do not start (and pay for) the lines still waiting.
                stop.set()
                raise
        if failures:
            raise incomplete_voice_error(len(failures), len(jobs), failures[0])

    def _create_audio(self, text: str) -> bytes:
        config = self._config
        payload: dict[str, Any] = {
            "text": text,
            "language_code": config.language,
            "voice_settings": _voice_settings(config.provider),
            "export_transcript": False,
        }
        if config.provider != "capcut":
            payload["model_id"] = config.model
        if config.provider != "elevenlabs":
            payload["provider"] = config.provider
        voice = urllib.parse.quote(config.voice_id, safe="")
        # Creating a task costs credits, so it is only repeated when the server refused it.
        task = self._retry(
            lambda: self._transport.call("POST", f"/v1/text-to-speech/{voice}", payload),
            on_network_error=False,
        )
        task_id = task.get("id")
        if not task_id:
            raise ValueError("ViBi returned no task id")
        result = self._wait(urllib.parse.quote(str(task_id), safe=""))
        audio_url = result.get("audio_url")
        if not audio_url:
            raise ValueError("ViBi finished the task without audio")
        audio = self._retry(lambda: self._transport.download(audio_url))
        if not audio:
            raise ValueError("ViBi returned an empty audio file")
        return audio

    def _wait(self, task_id: str) -> dict[str, Any]:
        deadline = self._clock() + TASK_TIMEOUT_SECONDS
        while self._clock() < deadline:
            task = self._retry(lambda: self._transport.call("GET", f"/v1/history/{task_id}"))
            if task.get("status") == "completed":
                return task.get("result") or {}
            if task.get("status") == "failed":
                raise DubbingError(f"ViBi could not read a line: {task.get('error') or 'unknown'}")
            self._sleeper(POLL_SECONDS)
        raise DubbingError(f"ViBi did not finish a line within {TASK_TIMEOUT_SECONDS} seconds.")

    def _retry(self, operation: Callable[[], Any], on_network_error: bool = True) -> Any:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                return operation()
            except VibiHttpError as exc:
                if exc.status not in BUSY_STATUS or attempt == MAX_ATTEMPTS:
                    raise
            except OSError:
                if not on_network_error or attempt == MAX_ATTEMPTS:
                    raise
            self._sleeper(2.0**attempt)
        raise RuntimeError("retry loop exited unexpectedly")


def _voice_settings(provider: str) -> dict[str, float]:
    if provider == "minimax":
        return {"speed": 1.0, "pitch": 0, "vol": 1.0}
    if provider == "capcut":
        return {"speed": 1.0, "pitch": 0}
    return {"stability": 0.5, "similarity_boost": 0.75, "speed": 1.0}


def _error_message(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace")
    try:
        payload = json.loads(text)
        return str(payload.get("message") or payload.get("error") or payload)[:300]
    except (ValueError, AttributeError):
        return text.strip()[:300]


def _explain(error: VibiHttpError) -> str:
    if error.status == 401:
        return f"ViBi rejected the API key. Check {KEY_NAME} in the .env file."
    return f"ViBi returned HTTP {error.status}: {error}"
