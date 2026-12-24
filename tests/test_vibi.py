from pathlib import Path
from typing import Any

import pytest

from video_downloader.dubbing.vibi import VibiConfig, VibiHttpError, VibiSpeechSynthesizer
from video_downloader.errors import DubbingError


class FakeTransport:
    """Finish every task on its second status check."""

    def __init__(self) -> None:
        self.created: list[dict[str, Any]] = []
        self.checks: dict[str, int] = {}
        self.create_errors: list[Exception] = []

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        if method == "POST":
            if self.create_errors:
                raise self.create_errors.pop(0)
            assert path == "/v1/text-to-speech/voice%2F1"
            assert body is not None
            self.created.append(body)
            return {"id": body["text"]}
        self.checks[path] = self.checks.get(path, 0) + 1
        if self.checks[path] == 1:
            return {"status": "processing"}
        if path.endswith("bad"):
            return {"status": "failed", "error": "unreadable"}
        return {"status": "completed", "result": {"audio_url": "https://cdn.example/a.mp3"}}

    def download(self, url: str) -> bytes:
        assert url == "https://cdn.example/a.mp3"
        return b"mp3"


def make(transport: FakeTransport, provider: str = "minimax") -> VibiSpeechSynthesizer:
    config = VibiConfig(api_key="secret-value", voice_id="voice/1", provider=provider)
    return VibiSpeechSynthesizer(config, transport, sleeper=lambda _seconds: None)


def test_creates_waits_and_downloads_each_line(tmp_path: Path) -> None:
    transport = FakeTransport()
    jobs = [(name, tmp_path / f"{name}.clip") for name in ("a", "b", "c", "d", "e")]

    make(transport).synthesize(jobs)

    assert all(path.read_bytes() == b"mp3" for _text, path in jobs)
    assert len(transport.created) == 5
    assert transport.created[0]["provider"] == "minimax"
    assert transport.created[0]["model_id"] == "speech-2.8-hd"


def test_failed_line_does_not_lose_the_others(tmp_path: Path) -> None:
    jobs = [("ok", tmp_path / "1.clip"), ("bad", tmp_path / "2.clip")]

    with pytest.raises(DubbingError, match="1 of 2 lines.*unreadable"):
        make(FakeTransport()).synthesize(jobs)
    assert [path.name for path in tmp_path.iterdir()] == ["1.clip"]


def test_busy_server_is_retried_but_uncertain_creation_is_not(tmp_path: Path) -> None:
    transport = FakeTransport()
    transport.create_errors = [VibiHttpError(429, "busy")]
    make(transport).synthesize([("a", tmp_path / "a.clip")])
    assert len(transport.created) == 1

    transport.create_errors = [TimeoutError("timed out")]
    with pytest.raises(DubbingError, match="timed out"):
        make(transport).synthesize([("b", tmp_path / "b.clip")])
    assert len(transport.created) == 1


def test_account_error_stops_the_batch_without_showing_the_key(tmp_path: Path) -> None:
    transport = FakeTransport()
    transport.create_errors = [VibiHttpError(401, "bad key") for _ in range(50)]

    with pytest.raises(DubbingError, match="rejected the API key") as error:
        make(transport).synthesize([(str(n), tmp_path / f"{n}.clip") for n in range(50)])
    assert "secret-value" not in str(error.value)
    assert len(transport.create_errors) >= 40


def test_missing_key_is_explained(tmp_path: Path) -> None:
    speech = VibiSpeechSynthesizer(VibiConfig(api_key=""), FakeTransport())
    with pytest.raises(DubbingError, match="VIBI_API_KEY"):
        speech.synthesize([("a", tmp_path / "a.clip")])


def test_capcut_has_no_model_and_voices_are_kept_apart(tmp_path: Path) -> None:
    transport = FakeTransport()
    speech = make(transport, provider="capcut")
    speech.synthesize([("a", tmp_path / "a.clip")])

    assert "model_id" not in transport.created[0]
    assert speech.voice_id != make(transport).voice_id
