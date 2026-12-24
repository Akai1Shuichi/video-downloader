import pytest
from yt_dlp import YoutubeDL

from video_downloader.format_selector import quality_label, select_format
from video_downloader.models import Quality

TIKTOK = [(576, 1024), (720, 1280), (1080, 1920)]


def choose(quality: Quality, sizes: list[tuple[int, int]], codec: str = "h264") -> int:
    """Let yt-dlp itself pick a format and return its shorter side."""
    selection = select_format(quality)
    options = {"format": selection.selector, "format_sort": selection.sort, "quiet": True}
    formats = [
        {"format_id": str(w), "url": "https://example.com/v.mp4", "ext": "mp4", "width": w,
         "height": h, "vcodec": codec, "acodec": "aac"}
        for w, h in sizes
    ]
    with YoutubeDL(options) as ydl:
        info = ydl.process_video_result(
            {"id": "1", "title": "t", "formats": formats, "extractor": "x"}, download=False
        )
    return min(info["width"], info["height"])


@pytest.mark.parametrize(
    ("quality", "expected"), [("best", 1080), ("1080", 1080), ("720", 720), ("480", 576)]
)
def test_vertical_video_is_measured_by_its_shorter_side(quality: Quality, expected: int) -> None:
    assert choose(quality, TIKTOK) == expected


def test_horizontal_video_falls_back_to_lower_quality() -> None:
    assert choose("1080", [(640, 360), (1280, 720)]) == 720


def test_format_sort_prefers_h264_for_broad_playback_compatibility() -> None:
    assert select_format("720").sort == [
        "vcodec:h264", "res:720", "fps", "acodec:aac", "ext:mp4:m4a",
    ]


def test_label_names_the_real_quality() -> None:
    assert quality_label("best", 1080, 1920) is None
    assert quality_label("480", 576, 1024) == "576p"
    assert quality_label("480", None, None) == "480p"
