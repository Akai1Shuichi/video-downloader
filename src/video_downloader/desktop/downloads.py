"""Download several links at the same time and expose their progress to the app."""

from __future__ import annotations

import queue
import threading
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from video_downloader.desktop.jobs import JobCancelled
from video_downloader.downloader import DownloaderService
from video_downloader.dubbing.media import inspect_video
from video_downloader.errors import VideoDownloaderError
from video_downloader.models import Quality
from video_downloader.progress import ProgressEvent, ProgressStatus
from video_downloader.url_utils import detect_platform, normalize_url

SIMULTANEOUS = 2
MAX_THUMBNAIL_BYTES = 4 * 1024 * 1024
ACTIVE_STATES = {"queued", "reading", "downloading", "finishing"}


@dataclass(slots=True)
class Download:
    url: str
    quality: Quality
    folder: Path
    platform: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    state: str = "queued"
    title: str = ""
    uploader: str = ""
    duration: float | None = None
    thumbnail: bytes | None = None
    percent: float | None = None
    speed: float | None = None
    eta: int | None = None
    path: Path | None = None
    size: int | None = None
    resolution: int | None = None
    error: dict[str, str] | None = None
    cancel: bool = False

    @property
    def active(self) -> bool:
        return self.state in ACTIVE_STATES


class DownloadManager:
    def __init__(
        self,
        service_factory: Callable[..., Any] = DownloaderService,
        fetch_thumbnail: Callable[[str], bytes | None] | None = None,
    ) -> None:
        self._service_factory = service_factory
        self._fetch_thumbnail = fetch_thumbnail or fetch_image
        self._items: dict[str, Download] = {}
        self._lock = threading.Lock()
        self._queue: queue.Queue[Download] = queue.Queue()
        for number in range(SIMULTANEOUS):
            threading.Thread(target=self._work, name=f"download-{number}", daemon=True).start()

    def items(self) -> list[Download]:
        """Return downloads, newest first."""
        with self._lock:
            return list(reversed(self._items.values()))

    def add(self, link: str, quality: Quality, folder: Path) -> Download | None:
        """Queue a link; return ``None`` when it is already being downloaded."""
        url = normalize_url(link)
        item = Download(url, quality, folder, detect_platform(url))
        with self._lock:
            if any(other.active and other.url == url for other in self._items.values()):
                return None
            self._items[item.id] = item
        self._queue.put(item)
        return item

    def retry(self, item: Download) -> None:
        with self._lock:
            if item.active:
                return
            item.state, item.error, item.cancel = "queued", None, False
            item.percent = item.speed = item.eta = None
        self._queue.put(item)

    def cancel(self, item: Download) -> None:
        item.cancel = True

    def remove(self, item: Download) -> None:
        """Forget a finished download; its file is kept."""
        with self._lock:
            if not item.active:
                self._items.pop(item.id, None)

    def busy(self) -> bool:
        return any(item.active for item in self.items())

    def _work(self) -> None:
        while True:
            item = self._queue.get()
            try:
                self._check(item)
                self._run(item)
                item.state = "done"
            except JobCancelled:
                item.state = "cancelled"
            except VideoDownloaderError as exc:
                item.error = {"code": exc.code.value, "detail": str(exc)}
                item.state = "error"
            except Exception as exc:
                item.error = {"code": "UNKNOWN_ERROR", "detail": f"{type(exc).__name__}: {exc}"}
                item.state = "error"

    def _run(self, item: Download) -> None:
        def progress(event: ProgressEvent) -> None:
            self._check(item)
            if event.status is ProgressStatus.DOWNLOADING:
                item.state = "downloading"
                item.percent, item.speed, item.eta = event.percent, event.speed, event.eta
            elif event.status in (ProgressStatus.MERGING, ProgressStatus.VERIFYING):
                item.state = "finishing"

        def describe(info: dict[str, Any]) -> None:
            self._check(item)
            item.title = str(info.get("title") or "")
            item.uploader = str(info.get("uploader") or "")
            item.duration = info.get("duration")
            if item.thumbnail is None and (address := info.get("thumbnail")):
                item.thumbnail = self._fetch_thumbnail(str(address))

        item.state = "reading"
        service = self._service_factory(progress_callback=progress, info_callback=describe)
        path = service.download(item.url, item.folder, None, item.quality)
        item.path = path
        try:
            details = inspect_video(path)
            item.duration = details.duration
            item.resolution = min(details.width, details.height)
            item.size = path.stat().st_size
        except (VideoDownloaderError, OSError):
            pass  # The file is fine; only its description is missing.

    @staticmethod
    def _check(item: Download) -> None:
        if item.cancel:
            raise JobCancelled


def fetch_image(address: str) -> bytes | None:
    """Return the picture at an https address, or ``None`` when it cannot be loaded."""
    if not address.startswith("https://"):
        return None
    try:
        request = urllib.request.Request(address, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=8) as response:
            data = response.read(MAX_THUMBNAIL_BYTES + 1)
    except (OSError, ValueError):
        return None
    return data if len(data) <= MAX_THUMBNAIL_BYTES else None
