import base64
import json
from pathlib import Path

import pytest

from video_downloader.dubbing import gemini, settings
from video_downloader.dubbing.gemini import (
    GeminiHttpError,
    GeminiSpeechSynthesizer,
    GeminiTranslator,
    load_api_key,
)
from video_downloader.errors import DubbingError


def answer(items: list[dict[str, object]], status: str = "completed") -> dict[str, object]:
    text = json.dumps(items, ensure_ascii=False)
    return {
        "status": status,
        "steps": [
            {"type": "thought", "summary": []},
            {"type": "model_output", "content": [{"type": "text", "text": text}]},
        ],
    }


def test_translates_in_batches_with_context_and_restores_order() -> None:
    requests: list[dict[str, object]] = []

    def send(body, key):
        assert key == "test-key"
        assert body["store"] is False
        content = json.loads(body["input"])
        requests.append(content)
        items = [{"id": item["id"], "vi": f"vi {item['text']}"} for item in content["lines"]]
        return answer(items[::-1])

    lines = [str(number) for number in range(gemini.LINES_PER_REQUEST + 2)]
    result = GeminiTranslator(api_key="test-key", send=send).translate(lines)

    assert result == [f"vi {line}" for line in lines]
    assert [len(item["lines"]) for item in requests] == [gemini.LINES_PER_REQUEST, 2]
    assert requests[0]["previous"] == []
    assert requests[1]["previous"][-1] == {"text": "59", "vi": "vi 59"}


@pytest.mark.parametrize(
    "bad",
    [
        answer([{"id": 1, "vi": "a"}]),
        answer([{"id": 1, "vi": "a"}, {"id": 1, "vi": "b"}]),
        answer([{"id": 1, "vi": "a"}, {"id": 2, "vi": " "}]),
        answer([{"id": 1, "vi": "a"}, {"id": 2, "vi": "b"}], status="incomplete"),
        {"status": "completed", "steps": []},
    ],
)
def test_incomplete_answers_are_requested_again(bad) -> None:
    replies = [bad, answer([{"id": 1, "vi": "a"}, {"id": 2, "vi": "b"}])]
    delays: list[float] = []
    translator = GeminiTranslator(
        api_key="k", send=lambda _body, _key: replies.pop(0), sleeper=delays.append
    )

    assert translator.translate(["x", "y"]) == ["a", "b"]
    assert delays == [5.0]


def test_invalid_key_stops_immediately_without_showing_it() -> None:
    calls: list[int] = []

    def send(_body, _key):
        calls.append(1)
        raise GeminiHttpError(400, "API key not valid.", "API_KEY_INVALID")

    with pytest.raises(DubbingError) as error:
        GeminiTranslator(api_key="secret-value", send=send).translate(["x"])
    assert "rejected the API key" in str(error.value)
    assert "secret-value" not in str(error.value)
    assert calls == [1]


def test_quota_errors_back_off_then_explain() -> None:
    delays: list[float] = []

    def send(_body, _key):
        raise GeminiHttpError(429, "quota")

    with pytest.raises(DubbingError, match="quota reached"):
        GeminiTranslator(api_key="k", send=send, sleeper=delays.append).translate(["x"])
    assert delays == [5.0, 10.0, 20.0]


def test_error_body_may_be_wrapped_in_a_list() -> None:
    body = [{"error": {"message": "bad key", "details": [{"reason": "API_KEY_INVALID"}]}}]

    error = gemini._read_http_error(400, json.dumps(body).encode())

    assert (error.status, error.reason, str(error)) == (400, "API_KEY_INVALID", "bad key")
    assert gemini._read_http_error(502, b"<html>").status == 502


def test_key_comes_from_environment_then_env_file(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(gemini.KEY_NAME, raising=False)
    monkeypatch.setattr(settings, "PROJECT_ROOT", tmp_path)
    (tmp_path / ".env").write_text("GEMINI_API_KEY=\n", encoding="utf-8")
    with pytest.raises(DubbingError, match="aistudio"):
        load_api_key()

    (tmp_path / ".env").write_text("OTHER=1\nGEMINI_API_KEY='from-file'\n", encoding="utf-8")
    assert load_api_key() == "from-file"
    monkeypatch.setenv(gemini.KEY_NAME, "from-env")
    assert load_api_key() == "from-env"


def test_speech_keeps_finished_lines_when_another_fails(tmp_path: Path) -> None:
    def send(body, _key):
        text = body["input"][0]["content"][0]["text"]
        if text == "bad":
            raise GeminiHttpError(429, "quota")
        data = base64.b64encode(f"wav {text}".encode()).decode()
        content = [{"type": "audio", "mime_type": "audio/wav", "data": data}]
        return {"status": "completed", "steps": [{"type": "model_output", "content": content}]}

    speech = GeminiSpeechSynthesizer("male", api_key="k", send=send, sleeper=lambda _s: None)
    jobs = [("một", tmp_path / "1.clip"), ("bad", tmp_path / "2.clip")]

    with pytest.raises(DubbingError, match="1 of 2 lines have no voice"):
        speech.synthesize(jobs)
    assert [path.name for path in tmp_path.iterdir()] == ["1.clip"]
    assert (tmp_path / "1.clip").read_bytes() == "wav một".encode()
    assert speech.voice_id != GeminiSpeechSynthesizer("female").voice_id


def test_waits_as_long_as_gemini_asks() -> None:
    limited = GeminiHttpError(429, "limit: 3 requests per minute. Please retry in 13s or upgrade")
    replies: list[object] = [limited, limited, answer([{"id": 1, "vi": "a"}])]
    delays: list[float] = []

    def send(_body, _key):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    assert GeminiTranslator(api_key="k", send=send, sleeper=delays.append).translate(["x"]) == ["a"]
    assert delays == [14.0, 14.0]


def test_daily_limit_stops_without_waiting(tmp_path: Path) -> None:
    calls: list[int] = []

    def send(_body, _key):
        calls.append(1)
        raise GeminiHttpError(429, "limit: 10 requests per day. Please retry in 22h32m25s")

    speech = GeminiSpeechSynthesizer(api_key="k", send=send, sleeper=lambda _s: calls.append(0))
    with pytest.raises(DubbingError, match="3 of 3 lines"):
        speech.synthesize([(str(n), tmp_path / f"{n}.clip") for n in range(3)])
    assert calls == [1]
