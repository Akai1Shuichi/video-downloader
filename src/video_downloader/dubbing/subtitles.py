"""SRT files for editing and ASS files for burning into the video."""

from __future__ import annotations

import re

from video_downloader.dubbing.models import Cover, Placement, Segment
from video_downloader.errors import DubbingError

_TIMING = re.compile(
    r"(\d+):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d+):(\d{2}):(\d{2})[,.](\d{3})"
)


def to_srt(segments: list[Segment]) -> str:
    blocks = [
        f"{number}\n{_srt_time(item.start)} --> {_srt_time(item.end)}\n{item.text}\n"
        for number, item in enumerate(segments, start=1)
    ]
    return "\n".join(blocks)


def parse_srt(content: str) -> list[Segment]:
    """Read an SRT file, including one edited by hand; blank lines of text are dropped."""
    normalized = content.lstrip("\ufeff").replace("\r\n", "\n").strip()
    segments: list[Segment] = []
    for block in re.split(r"\n\s*\n", normalized):
        lines = block.splitlines()
        for position, line in enumerate(lines):
            match = _TIMING.search(line)
            if match:
                values = [int(value) for value in match.groups()]
                text = " ".join(part.strip() for part in lines[position + 1 :]).strip()
                if text:
                    segments.append(Segment(_seconds(values[:4]), _seconds(values[4:]), text))
                break
        else:
            if block.strip():
                raise DubbingError(f"Invalid subtitle block: {block[:80]!r}")
    return sorted(segments, key=lambda item: item.start)


def subtitle_times(segments: list[Segment], placements: list[Placement]) -> list[Segment]:
    """Show every line while its voice plays, without overlapping the next line."""
    timed: list[Segment] = []
    for index, (segment, placement) in enumerate(zip(segments, placements, strict=True)):
        end = max(segment.end, placement.end)
        if index + 1 < len(placements):
            end = min(end, placements[index + 1].start)
        timed.append(Segment(placement.start, end, segment.text))
    return timed


def to_ass(
    segments: list[Segment], width: int, height: int, middle: float | None = None
) -> str:
    """Build subtitles scaled to the frame, higher up on vertical videos.

    ``middle`` is the height of the covered original subtitles, as a fraction of the frame;
    single lines are centered on it and longer ones grow upwards.
    """
    font_size = max(14, round(min(width, height) * 0.055))
    margin_side = round(width * 0.06)
    margin_bottom = round(height * (0.16 if height > width else 0.06))
    if middle is not None:
        margin_bottom = max(round(height * 0.015), round(height * (1 - middle) - font_size * 0.6))
    outline = max(1, round(font_size * 0.09))
    header = (
        "[Script Info]\nScriptType: v4.00+\nWrapStyle: 0\nScaledBorderAndShadow: yes\n"
        f"PlayResX: {width}\nPlayResY: {height}\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,Arial,{font_size},&H00FFFFFF,&H00000000,&H00000000,-1,1,{outline},0,2,"
        f"{margin_side},{margin_side},{margin_bottom},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Text\n"
    )
    events = [
        f"Dialogue: 0,{_ass_time(item.start)},{_ass_time(item.end)},Default,"
        f"{_escape_ass(item.text)}\n"
        for item in segments
    ]
    return header + "".join(events)


def to_cover_mask(covers: list[Cover], width: int, height: int, top: int, strip: int) -> str:
    """Draw white soft-edged boxes over the covered areas of a horizontal strip of the frame."""
    soft = max(1, round(strip * 0.05))
    header = (
        "[Script Info]\nScriptType: v4.00+\nScaledBorderAndShadow: yes\n"
        f"PlayResX: {width}\nPlayResY: {strip}\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,Arial,20,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,1,0,0,7,0,0,0,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Text\n"
    )
    events = []
    for item in covers:
        left, right = round(item.left * width), round(item.right * width)
        upper, lower = round(item.top * height) - top, round(item.bottom * height) - top
        events.append(
            f"Dialogue: 0,{_ass_time(item.start)},{_ass_time(item.end)},Default,"
            f"{{\\pos(0,0)\\blur{soft}\\p1}}m {left} {upper} l {right} {upper} "
            f"{right} {lower} {left} {lower}{{\\p0}}\n"
        )
    return header + "".join(events)


def _escape_ass(text: str) -> str:
    # Braces open ASS override tags and backslashes start escapes.
    return " ".join(text.replace("\\", "/").replace("{", "(").replace("}", ")").split())


def _seconds(parts: list[int]) -> float:
    hours, minutes, seconds, milliseconds = parts
    return hours * 3600 + minutes * 60 + seconds + milliseconds / 1000


def _srt_time(value: float) -> str:
    total = max(0, round(value * 1000))
    seconds, milliseconds = divmod(total, 1000)
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d},{milliseconds:03d}"


def _ass_time(value: float) -> str:
    total = max(0, round(value * 100))
    seconds, centiseconds = divmod(total, 100)
    return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}.{centiseconds:02d}"
