"""Translation of transcript lines into Vietnamese."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Protocol

from video_downloader.dubbing.transcriber import INSTALL_HINT
from video_downloader.errors import DubbingError

MAX_BATCH_CHARACTERS = 3000


class Translator(Protocol):
    def translate(self, lines: list[str]) -> list[str]:
        """Return exactly one Vietnamese line per input line, in order."""
        ...


class GoogleFreeTranslator:
    """Translate through the public Google Translate page; no API key needed."""

    def __init__(
        self,
        translate_text: Callable[[str], str] | None = None,
        max_attempts: int = 3,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self._translate_text = translate_text
        self._max_attempts = max_attempts
        self._sleeper = sleeper

    def translate(self, lines: list[str]) -> list[str]:
        flat = [" ".join(line.split()) for line in lines]
        translated: list[str] = []
        for batch in split_batches(flat, MAX_BATCH_CHARACTERS):
            result = self._request("\n".join(batch)).split("\n")
            if len(result) != len(batch):
                # Google merged or split lines; keep timing correct by going one by one.
                result = [self._request(line) for line in batch]
            translated.extend(" ".join(line.split()) for line in result)
        return translated

    def _request(self, text: str) -> str:
        call = self._translate_text or self._create_client()
        self._translate_text = call
        for attempt in range(1, self._max_attempts + 1):
            try:
                return call(text) or ""
            except Exception as exc:
                if type(exc).__name__ == "TooManyRequests":
                    raise DubbingError(
                        "Google Translate is blocking requests from this network. Try again "
                        "later; the recognized speech is kept, so it will not be redone."
                    ) from exc
                if attempt == self._max_attempts:
                    raise DubbingError(f"Translation failed: {exc}") from exc
                self._sleeper(2.0**attempt)
        raise RuntimeError("retry loop exited unexpectedly")

    @staticmethod
    def _create_client() -> Callable[[str], str]:
        try:
            from deep_translator import GoogleTranslator
        except ImportError as exc:
            raise DubbingError(f"deep-translator is not installed. {INSTALL_HINT}") from exc
        return GoogleTranslator(source="auto", target="vi").translate


def split_batches(lines: list[str], maximum: int) -> list[list[str]]:
    """Group consecutive lines so each joined batch stays within ``maximum`` characters."""
    batches: list[list[str]] = []
    size = 0
    for line in lines:
        if batches and size + 1 + len(line) <= maximum:
            batches[-1].append(line)
            size += 1 + len(line)
        else:
            batches.append([line])
            size = len(line)
    return batches
