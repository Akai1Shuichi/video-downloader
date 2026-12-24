"""Vietnamese speech synthesis through Microsoft Edge voices."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Protocol

from video_downloader.dubbing.transcriber import INSTALL_HINT
from video_downloader.errors import DubbingError

VOICES = {"female": "vi-VN-HoaiMyNeural", "male": "vi-VN-NamMinhNeural"}
CONCURRENT_REQUESTS = 2
MAX_ATTEMPTS = 3


class SpeechSynthesizer(Protocol):
    voice_id: str
    """Identifies the voice, so clips of different voices are never mixed."""

    def synthesize(self, jobs: list[tuple[str, Path]]) -> None:
        """Write one audio file for every ``(text, path)`` job."""
        ...


class EdgeSpeechSynthesizer:
    def __init__(self, voice: str = "female") -> None:
        self._voice = self.voice_id = VOICES[voice]

    def synthesize(self, jobs: list[tuple[str, Path]]) -> None:
        try:
            import edge_tts  # noqa: F401
        except ImportError as exc:
            raise DubbingError(f"edge-tts is not installed. {INSTALL_HINT}") from exc
        asyncio.run(self._synthesize_all(jobs))

    async def _synthesize_all(self, jobs: list[tuple[str, Path]]) -> None:
        limit = asyncio.Semaphore(CONCURRENT_REQUESTS)

        async def run(text: str, path: Path) -> None:
            async with limit:
                await self._synthesize_one(text, path)

        # Let every line finish so that finished clips are reused when the command is repeated.
        results = await asyncio.gather(
            *(run(text, path) for text, path in jobs), return_exceptions=True
        )
        failures = [item for item in results if isinstance(item, BaseException)]
        if failures:
            raise incomplete_voice_error(len(failures), len(jobs), failures[0])

    async def _synthesize_one(self, text: str, path: Path) -> None:
        import edge_tts

        partial = path.with_suffix(".tmp")
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                await edge_tts.Communicate(text, self._voice).save(str(partial))
                partial.replace(path)
                return
            except Exception as exc:
                if attempt == MAX_ATTEMPTS:
                    raise DubbingError(f"Speech synthesis failed for '{text}': {exc}") from exc
                await asyncio.sleep(2.0**attempt)


def incomplete_voice_error(missing: int, total: int, cause: BaseException) -> DubbingError:
    return DubbingError(
        f"{missing} of {total} lines have no voice yet; run the same command again to retry "
        f"only those. {cause}"
    )
