"""Browser-assisted stream resolver for platforms with complex anti-bot measures."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from video_downloader.errors import VideoUnavailableError


class BrowserResolverError(Exception):
    """Raised when browser-assisted resolution fails."""


@dataclass(frozen=True, slots=True)
class DouyinStream:
    """One encoding of a video; ``size`` is its shorter side in pixels."""

    urls: tuple[str, ...]
    size: int
    bit_rate: int
    is_h264: bool


@dataclass(frozen=True, slots=True)
class DouyinMediaInfo:
    title: str
    video_id: str
    duration_seconds: int | None
    uploader: str | None
    thumbnail_url: str | None
    streams: tuple[DouyinStream, ...]

    def select(self, limit: int | None) -> DouyinStream:
        """Return the best stream up to ``limit``, or the smallest one above it."""
        fitting = [item for item in self.streams if limit is None or item.size <= limit]
        if fitting:
            return max(fitting, key=lambda item: (item.is_h264, item.size, item.bit_rate))
        return min(self.streams, key=lambda item: (not item.is_h264, item.size))


def resolve_douyin_via_browser(
    video_url: str,
    timeout_seconds: int = 20,
) -> DouyinMediaInfo:
    """Launch a browser briefly to capture the Douyin aweme_detail response."""
    driver = _launch_browser()
    try:
        driver.set_page_load_timeout(timeout_seconds)
        try:
            driver.get(video_url)
        except Exception:
            # The page can keep loading media after the details have arrived.
            pass
        detail = _wait_for_detail(driver, timeout_seconds)
        _save_cookies(driver)
        return parse_detail(detail)
    finally:
        try:
            driver.quit()
        except Exception:
            pass


def _launch_browser() -> Any:
    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options as ChromeOptions
        from selenium.webdriver.edge.options import Options as EdgeOptions
    except ImportError as exc:
        raise BrowserResolverError("Selenium is required. Run: pip install selenium") from exc

    last_error: Exception | None = None
    for options_cls, driver_cls in (
        (ChromeOptions, webdriver.Chrome),
        (EdgeOptions, webdriver.Edge),
    ):
        options = options_cls()
        options.add_argument("--disable-gpu")
        options.add_argument("--mute-audio")
        options.add_argument("--window-size=1000,700")
        options.page_load_strategy = "eager"
        options.set_capability("goog:loggingPrefs", {"performance": "ALL"})
        try:
            return driver_cls(options=options)
        except Exception as exc:
            last_error = exc
    raise BrowserResolverError(f"Could not launch browser: {last_error}")


def _wait_for_detail(driver: Any, timeout_seconds: int) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        time.sleep(0.5)
        try:
            entries = driver.get_log("performance")
        except Exception as exc:
            raise BrowserResolverError("The browser window was closed too early.") from exc
        for entry in entries:
            payload = _read_detail_response(driver, entry)
            if not payload:
                continue
            if payload.get("aweme_detail"):
                return payload["aweme_detail"]
            reason = (payload.get("filter_detail") or {}).get("filter_reason")
            if reason:
                raise VideoUnavailableError(
                    f"This Douyin video is private, deleted, or blocked ({reason})."
                )
    raise BrowserResolverError("Could not intercept video details from Douyin page.")


def _read_detail_response(driver: Any, entry: dict[str, Any]) -> dict[str, Any] | None:
    try:
        message = json.loads(entry["message"])["message"]
        if message.get("method") != "Network.responseReceived":
            return None
        if "aweme/detail" not in message["params"]["response"]["url"]:
            return None
        body = driver.execute_cdp_cmd(
            "Network.getResponseBody", {"requestId": message["params"]["requestId"]}
        ).get("body")
        return json.loads(body) if body else None
    except Exception:
        # The body may not be complete yet; the page usually requests it again.
        return None


def _save_cookies(driver: Any) -> None:
    """Keep the session cookies so that later downloads may not need a browser."""
    try:
        lines = ["# Netscape HTTP Cookie File\n"]
        for cookie in driver.get_cookies():
            domain = cookie.get("domain", ".douyin.com")
            domain = ".douyin.com" if "douyin.com" in domain else "." + domain.lstrip(".")
            expiry = int(cookie.get("expiry") or 2147483647)
            if name := cookie.get("name"):
                value = cookie.get("value", "")
                lines.append(f"{domain}\tTRUE\t/\tTRUE\t{expiry}\t{name}\t{value}\n")
        if len(lines) > 1:
            (Path.cwd() / "cookies.txt").write_text("".join(lines), encoding="utf-8")
    except Exception:
        pass


def parse_detail(detail: dict[str, Any]) -> DouyinMediaInfo:
    """Read the title and every available stream from an aweme_detail object."""
    video = detail.get("video") or {}
    streams = []
    for item in video.get("bit_rate") or []:
        if stream := _parse_stream(item.get("play_addr"), item, video):
            streams.append(stream)
    if not streams and (stream := _parse_stream(video.get("play_addr"), {}, video)):
        streams.append(stream)
    if not streams:
        raise BrowserResolverError("No downloadable stream URLs found in video details.")
    covers = (video.get("cover") or {}).get("url_list") or []
    duration = detail.get("duration")
    return DouyinMediaInfo(
        title=detail.get("desc") or "douyin_video",
        video_id=str(detail.get("aweme_id") or "unknown"),
        duration_seconds=int(duration / 1000) if duration else None,
        uploader=(detail.get("author") or {}).get("nickname"),
        thumbnail_url=covers[0] if covers else None,
        streams=tuple(streams),
    )


def _parse_stream(
    address: dict[str, Any] | None, item: dict[str, Any], video: dict[str, Any]
) -> DouyinStream | None:
    urls = tuple((address or {}).get("url_list") or ())
    if not address or not urls:
        return None
    width = address.get("width") or video.get("width") or 0
    height = address.get("height") or video.get("height") or 0
    return DouyinStream(
        urls=urls,
        size=min(width, height),
        bit_rate=int(item.get("bit_rate") or 0),
        is_h264=not (item.get("is_h265") or item.get("is_bytevc1")),
    )
