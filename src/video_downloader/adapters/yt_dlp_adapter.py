"""Thin adapter around the yt-dlp Python API."""

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from yt_dlp import YoutubeDL
from yt_dlp.networking.impersonate import ImpersonateTarget
from yt_dlp.utils import YoutubeDLError

from video_downloader.cookies import ensure_netscape_cookie_file, get_default_cookie_file
from video_downloader.errors import (
    NetworkError,
    VideoDownloaderError,
    WriteError,
    map_external_error,
)
from video_downloader.filename import build_safe_stem
from video_downloader.format_selector import QUALITY_LIMITS, quality_label, select_format
from video_downloader.media_probe import MediaProbe, source_has_audio
from video_downloader.models import Browser, Quality
from video_downloader.progress import (
    ProgressCallback,
    ProgressEvent,
    ProgressStatus,
    event_from_yt_dlp,
)
from video_downloader.url_utils import detect_platform

CHROME_IMPERSONATION = ImpersonateTarget("chrome")

InfoCallback = Callable[[dict[str, Any]], None]
"""Receives the yt-dlp metadata of a video just before its download starts."""


class _SilentLogger:
    def debug(self, _message: str) -> None:
        pass

    def info(self, _message: str) -> None:
        pass

    def warning(self, _message: str) -> None:
        pass

    def error(self, _message: str) -> None:
        pass


class YtDlpAdapter:
    """Download one video through ``yt_dlp.YoutubeDL``."""

    def __init__(
        self,
        media_probe: MediaProbe | None = None,
        progress_callback: ProgressCallback | None = None,
        cookies_from_browser: Browser | None = None,
        browser_profile: str | None = None,
        cookies_file: Path | None = None,
        info_callback: InfoCallback | None = None,
    ) -> None:
        self._info_callback = info_callback
        self._media_probe = media_probe or MediaProbe()
        self._progress_callback = progress_callback
        self._browser_cookies = (
            (cookies_from_browser, browser_profile, None, None)
            if cookies_from_browser
            else None
        )
        cookie_path = cookies_file or (
            get_default_cookie_file() if not cookies_from_browser else None
        )
        self._cookies_file = ensure_netscape_cookie_file(cookie_path) if cookie_path else None

    def get_metadata(self, url: str) -> dict[str, Any]:
        """Extract metadata without downloading media."""
        options: dict[str, Any] = {
            "extractor_retries": 0,
            "logger": _SilentLogger(),
            "no_warnings": True,
            "noplaylist": True,
            "quiet": True,
            "socket_timeout": 20,
            "skip_download": True,
        }
        if detect_platform(url) in {"tiktok", "douyin"}:
            options["impersonate"] = CHROME_IMPERSONATION
        if self._cookies_file:
            options["cookiefile"] = self._cookies_file
        elif self._browser_cookies:
            options["cookiesfrombrowser"] = self._browser_cookies
        try:
            with YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
        except YoutubeDLError as exc:
            mapped_error = map_external_error(exc)
            if detect_platform(url) == "douyin":
                try:
                    return self._get_douyin_metadata_via_browser(url)
                except VideoDownloaderError:
                    raise
                except Exception:
                    raise mapped_error from exc
            raise mapped_error from exc

        if not info:
            raise map_external_error(RuntimeError("yt-dlp returned no video information."))
        return info

    def download(
        self,
        url: str,
        output_dir: Path,
        filename: str | None = None,
        quality: Quality = "best",
    ) -> Path:
        self._media_probe.ensure_tools()
        format_selection = select_format(quality)
        options: dict[str, Any] = {
            "continuedl": True,
            "extractor_retries": 0,
            "file_access_retries": 0,
            "format": format_selection.selector,
            "format_sort": format_selection.sort,
            "fragment_retries": 0,
            "logger": _SilentLogger(),
            "merge_output_format": "mp4",
            "no_progress": True,
            "no_warnings": True,
            "noplaylist": True,
            "nopart": False,
            "overwrites": False,
            "retries": 0,
            "socket_timeout": 20,
        }
        if detect_platform(url) in {"tiktok", "douyin"}:
            options["impersonate"] = CHROME_IMPERSONATION
        if self._cookies_file:
            options["cookiefile"] = self._cookies_file
        elif self._browser_cookies:
            options["cookiesfrombrowser"] = self._browser_cookies
        if self._progress_callback:
            options["progress_hooks"] = [self._on_progress]
            options["postprocessor_hooks"] = [self._on_postprocessor]

        try:
            with YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
                if not info:
                    raise map_external_error(
                        RuntimeError("yt-dlp returned no video information.")
                    )
                if self._info_callback:
                    self._info_callback(info)
                safe_stem = build_safe_stem(
                    title=str(info.get("title") or "video"),
                    video_id=str(info.get("id") or "unknown"),
                    custom_name=filename,
                    quality_label=quality_label(quality, info.get("width"), info.get("height")),
                )
                ydl.params["outtmpl"] = {
                    "default": str(output_dir / f"{safe_stem}.%(ext)s")
                }
                ydl.process_info(info)
                file_path = self._resolve_file_path(ydl, info, output_dir, safe_stem)
        except YoutubeDLError as exc:
            mapped_error = map_external_error(exc)
            if detect_platform(url) == "douyin":
                try:
                    return self._download_douyin_via_browser(
                        url, output_dir, filename, quality
                    )
                except VideoDownloaderError:
                    raise
                except Exception:
                    raise mapped_error from exc
            raise mapped_error from exc
        except OSError as exc:
            raise WriteError(f"Could not write the downloaded file: {exc}") from exc

        file_path = self._ensure_inside_output(file_path, output_dir)
        if not file_path.is_file() or file_path.stat().st_size == 0:
            message = f"Download finished but no valid output file was found: {file_path}"
            raise WriteError(message)
        self._emit(ProgressEvent(ProgressStatus.VERIFYING))
        self._media_probe.verify(file_path, require_audio=source_has_audio(info))
        return file_path

    @staticmethod
    def _resolve_file_path(
        ydl: YoutubeDL,
        info: dict[str, Any],
        output_dir: Path,
        safe_stem: str,
    ) -> Path:
        final_path = info.get("filepath")
        if final_path and Path(final_path).is_file():
            return Path(final_path)

        requested_downloads = info.get("requested_downloads") or []
        if requested_downloads:
            downloaded_path = requested_downloads[0].get("filepath")
            if downloaded_path and Path(downloaded_path).is_file():
                return Path(downloaded_path)

        filename = info.get("_filename") or ydl.prepare_filename(info)
        if filename and Path(filename).is_file():
            return Path(filename)

        candidates = [
            path
            for path in output_dir.glob(f"{safe_stem}.*")
            if path.is_file() and path.suffix not in {".part", ".ytdl"}
        ]
        if candidates:
            return max(candidates, key=lambda path: path.stat().st_mtime)
        return Path(filename)

    @staticmethod
    def _ensure_inside_output(file_path: Path, output_dir: Path) -> Path:
        resolved_file = file_path.resolve()
        resolved_output = output_dir.resolve()
        if not resolved_file.is_relative_to(resolved_output):
            raise WriteError("yt-dlp returned a file outside the selected output directory.")
        return resolved_file

    def _on_progress(self, data: dict[str, object]) -> None:
        event = event_from_yt_dlp(data)
        if event:
            self._emit(event)

    def _on_postprocessor(self, data: dict[str, object]) -> None:
        if data.get("status") == "started" and data.get("postprocessor") == "Merger":
            self._emit(ProgressEvent(ProgressStatus.MERGING))

    def _emit(self, event: ProgressEvent) -> None:
        if self._progress_callback:
            self._progress_callback(event)

    def _get_douyin_metadata_via_browser(self, url: str) -> dict[str, Any]:
        from video_downloader.browser_resolver import resolve_douyin_via_browser

        return _douyin_metadata(resolve_douyin_via_browser(url), url)

    def _download_douyin_via_browser(
        self,
        url: str,
        output_dir: Path,
        filename: str | None = None,
        quality: Quality = "best",
    ) -> Path:
        from video_downloader.browser_resolver import resolve_douyin_via_browser

        media_info = resolve_douyin_via_browser(url)
        if self._info_callback:
            self._info_callback(_douyin_metadata(media_info, url))
        stream = media_info.select(QUALITY_LIMITS[quality])
        safe_stem = build_safe_stem(
            title=media_info.title,
            video_id=media_info.video_id,
            custom_name=filename,
            quality_label=quality_label(quality, stream.size, stream.size),
        )
        file_path = self._ensure_inside_output(output_dir / f"{safe_stem}.mp4", output_dir)
        if not file_path.is_file():
            self._fetch_file(stream.urls, file_path)
        self._emit(ProgressEvent(ProgressStatus.VERIFYING))
        self._media_probe.verify(file_path, require_audio=False)
        return file_path

    def _fetch_file(self, urls: tuple[str, ...], target: Path) -> None:
        """Stream the first address that works into ``target``, reporting progress."""
        from curl_cffi import requests

        partial = target.with_name(target.name + ".part")
        problem = "no address"
        for address in urls:
            try:
                with requests.Session(impersonate="chrome") as session:
                    response = session.get(
                        address,
                        headers={"Referer": "https://www.douyin.com/"},
                        stream=True,
                        timeout=30,
                    )
                    if response.status_code not in (200, 206):
                        problem = f"HTTP {response.status_code}"
                        continue
                    total = int(response.headers.get("Content-Length") or 0) or None
                    received, started = 0, time.monotonic()
                    with partial.open("wb") as out:
                        for chunk in response.iter_content(chunk_size=256 * 1024):
                            out.write(chunk)
                            received += len(chunk)
                            speed = received / max(time.monotonic() - started, 0.001)
                            self._emit(
                                ProgressEvent(
                                    ProgressStatus.DOWNLOADING,
                                    downloaded_bytes=received,
                                    total_bytes=total,
                                    speed=speed,
                                    eta=round((total - received) / speed) if total else None,
                                )
                            )
                if not received or (total and received != total):
                    problem = "the file is incomplete"
                    continue
                partial.replace(target)
                return
            except requests.RequestsError as exc:
                problem = str(exc)
            finally:
                partial.unlink(missing_ok=True)
        raise NetworkError(f"Could not download the Douyin video: {problem}")


def _douyin_metadata(media_info: Any, url: str) -> dict[str, Any]:
    return {
        "id": media_info.video_id,
        "title": media_info.title,
        "platform": "douyin",
        "uploader": media_info.uploader or "unknown",
        "duration": media_info.duration_seconds,
        "thumbnail": media_info.thumbnail_url,
        "formats": [
            {"format_id": str(number), "ext": "mp4", "height": stream.size}
            for number, stream in enumerate(media_info.streams)
        ],
        "webpage_url": url,
    }
