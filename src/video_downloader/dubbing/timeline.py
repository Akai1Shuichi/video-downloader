"""Fit synthesized lines into the time available in the video."""

from video_downloader.dubbing.models import Placement, Segment

MAX_TEMPO = 1.5


def plan_timeline(
    segments: list[Segment], durations: list[float], max_tempo: float = MAX_TEMPO
) -> list[Placement]:
    """Place lines in order without overlap.

    A line may use the time until the next line starts. When it is longer, it is sped up to
    at most ``max_tempo``; any remainder pushes the following line back.
    """
    placements: list[Placement] = []
    cursor = 0.0
    for index, (segment, duration) in enumerate(zip(segments, durations, strict=True)):
        start = max(segment.start, cursor)
        is_last = index + 1 == len(segments)
        available = (segment.end if is_last else segments[index + 1].start) - start
        tempo = 1.0
        if duration > available:
            tempo = min(max_tempo, duration / available) if available > 0 else max_tempo
        cursor = start + duration / tempo
        placements.append(Placement(start, cursor, tempo))
    return placements
