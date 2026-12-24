"""Data shared by the dubbing stages."""

from collections.abc import Callable
from dataclasses import dataclass

StatusCallback = Callable[[str], None]


@dataclass(frozen=True, slots=True)
class Segment:
    """One spoken line, timed in seconds from the start of the video."""

    start: float
    end: float
    text: str


@dataclass(frozen=True, slots=True)
class Placement:
    """Where a synthesized line is played and how much it is sped up."""

    start: float
    end: float
    tempo: float


@dataclass(frozen=True, slots=True)
class Cover:
    """A subtitle in the picture: when it is shown and where, as fractions of the frame."""

    start: float
    end: float
    left: float
    top: float
    right: float
    bottom: float


@dataclass(frozen=True, slots=True)
class ScreenScan:
    """Everything learned from the subtitles in the picture."""

    segments: list[Segment]
    covers: list[Cover]
