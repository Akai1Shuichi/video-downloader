"""yt-dlp format selection rules for supported quality levels."""

from dataclasses import dataclass

from video_downloader.models import Quality

QUALITY_LIMITS: dict[Quality, int | None] = {
    "best": None,
    "1080": 1080,
    "720": 720,
    "480": 480,
}


@dataclass(frozen=True, slots=True)
class FormatSelection:
    """Format expression and stable preference order passed to yt-dlp."""

    selector: str
    sort: list[str]


def select_format(quality: Quality) -> FormatSelection:
    """Prefer the best video up to the requested quality.

    Quality is the shorter side, so a vertical 1080x1920 video is 1080p. When the source only
    offers larger versions, the smallest of them is used instead of failing.
    """
    limit = QUALITY_LIMITS[quality]
    return FormatSelection(
        selector="bv*+ba/b",
        # Prefer broadly playable H.264 before resolution. TikTok commonly offers its
        # highest-resolution streams only as HEVC; many players then expose just the
        # MP3 audio track and make the downloaded MP4 appear audio-only.
        sort=[
            "vcodec:h264",
            f"res:{limit}" if limit else "res",
            "fps",
            "acodec:aac",
            "ext:mp4:m4a",
        ],
    )


def quality_label(quality: Quality, width: object, height: object) -> str | None:
    """Name the quality that was really selected, or the requested one when unknown."""
    if quality == "best":
        return None
    if isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0:
        return f"{min(width, height)}p"
    return f"{quality}p"
