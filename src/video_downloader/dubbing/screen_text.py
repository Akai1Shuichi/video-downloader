"""Read subtitles that are part of the picture, using PP-OCR models on this computer."""

from __future__ import annotations

import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from video_downloader.dubbing import media
from video_downloader.dubbing.model_store import ModelFile, ensure_model
from video_downloader.dubbing.models import Cover, ScreenScan, Segment, StatusCallback
from video_downloader.dubbing.transcriber import INSTALL_HINT
from video_downloader.errors import DubbingError, FfmpegMissingError

if TYPE_CHECKING:
    import numpy

_REPOSITORY = (
    "https://huggingface.co/SWHL/RapidOCR/resolve/1cfba2e90fc938db55889873735088de210cc173/PP-OCRv4"
)
DETECTOR = ModelFile(
    "ppocr-v4-det.onnx",
    f"{_REPOSITORY}/ch_PP-OCRv4_det_infer.onnx",
    "d2a7720d45a54257208b1e13e36a8479894cb74155a5efe29462512d42f49da9",
    5,
)
READER = ModelFile(
    "ppocr-v4-rec.onnx",
    f"{_REPOSITORY}/ch_PP-OCRv4_rec_infer.onnx",
    "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b",
    11,
)

FRAMES_PER_SECOND = 4
BAND_TOP = 0.5  # Subtitles are searched for in the lower half of the picture.
MIN_CONFIDENCE = 0.6
COVER_CONFIDENCE = 0.3  # Hide text even when it is too unclear to translate.
MIN_SAMPLES = 2
SAME_TEXT = 0.6
CENTER_TOLERANCE = 0.2
MAX_CAPTION_SECONDS = 15  # Text shown longer than this is a title or a logo.


@dataclass(frozen=True, slots=True)
class TextLine:
    """One line of text in one frame; positions are fractions of the searched band."""

    text: str
    confidence: float
    left: float
    right: float
    top: float
    bottom: float

    @property
    def middle(self) -> float:
        return (self.top + self.bottom) / 2

    @property
    def height(self) -> float:
        return self.bottom - self.top


@dataclass(slots=True)
class _Caption:
    first: int
    last: int
    readings: list[tuple[str, float]] = field(default_factory=list)

    def best(self) -> str:
        """Let the samples vote, weighted by confidence."""
        scores: dict[str, float] = {}
        for text, confidence in self.readings:
            scores[text] = scores.get(text, 0.0) + confidence
        return max(scores, key=lambda text: scores[text])


class ScreenReader(Protocol):
    def scan(self, video: Path, duration: float) -> ScreenScan: ...


class SubtitleScreenReader:
    """Sample frames, read their text, and turn stable text into timed lines."""

    def __init__(self, status: StatusCallback | None = None) -> None:
        self._status = status

    def scan(self, video: Path, duration: float) -> ScreenScan:
        try:
            import numpy  # noqa: F401
            import onnxruntime
        except ImportError as exc:
            raise DubbingError(f"onnxruntime is not installed. {INSTALL_HINT}") from exc
        detector_path = ensure_model(DETECTOR, status=self._status)
        reader_path = ensure_model(READER, status=self._status)
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 4
        try:
            engine = TextEngine(
                onnxruntime.InferenceSession(str(detector_path), options),
                onnxruntime.InferenceSession(str(reader_path), options),
            )
        except Exception as exc:
            raise DubbingError(f"Could not start the text reader: {exc}") from exc

        info = media.inspect_video(video)
        frames: list[list[TextLine]] = []
        expected = max(1, round(duration * FRAMES_PER_SECOND))
        reported = 0
        for frame in _sample_frames(video, info, duration):
            frames.append(engine.read(frame))
            percent = min(100, len(frames) * 100 // expected)
            if self._status and percent >= reported + 5:
                reported = percent
                self._status(f"Reading text on screen: {percent}%")
        return ScreenScan(
            build_captions(frames, FRAMES_PER_SECOND, duration),
            build_covers(frames, FRAMES_PER_SECOND, duration),
        )


class TextEngine:
    """PP-OCR text detection and recognition for horizontal lines."""

    def __init__(self, detector: Any, reader: Any) -> None:
        self._detector = detector
        self._reader = reader
        characters = reader.get_modelmeta().custom_metadata_map["character"].splitlines()
        # Index 0 is the CTC blank; a space follows the listed characters.
        self._characters = ["", *characters, " "]

    def read(self, frame: numpy.ndarray) -> list[TextLine]:
        """Read the horizontally centered lines, which are the only possible subtitles."""
        height, width = frame.shape[:2]
        lines: list[TextLine] = []
        for left, top, right, bottom in self._find_boxes(frame):
            if abs(left + right - width) > CENTER_TOLERANCE * width:
                continue
            text, confidence = self._recognize(frame[top:bottom, left:right])
            if text.strip() and confidence >= COVER_CONFIDENCE:
                lines.append(
                    TextLine(
                        text.strip(), confidence,
                        left / width, right / width, top / height, bottom / height,
                    )
                )
        return lines

    def _find_boxes(self, frame: numpy.ndarray) -> list[tuple[int, int, int, int]]:
        import numpy

        height, width = frame.shape[:2]
        mean = numpy.array([0.485, 0.456, 0.406], numpy.float32)
        deviation = numpy.array([0.229, 0.224, 0.225], numpy.float32)
        image = (frame[:, :, ::-1].astype(numpy.float32) / 255 - mean) / deviation
        padded = numpy.zeros((-(-height // 32) * 32, -(-width // 32) * 32, 3), numpy.float32)
        padded[:height, :width] = image
        name = self._detector.get_inputs()[0].name
        batch = padded.transpose(2, 0, 1)[None]
        chances = self._detector.run(None, {name: batch})[0][0, 0, :height, :width]
        return find_boxes(chances)

    def _recognize(self, crop: numpy.ndarray) -> tuple[str, float]:
        import numpy

        width = max(16, round(crop.shape[1] * 48 / crop.shape[0]))
        image = resize(crop[:, :, ::-1].astype(numpy.float32), 48, width) / 127.5 - 1
        if width < 320:
            image = numpy.pad(image, ((0, 0), (0, 320 - width), (0, 0)))
        name = self._reader.get_inputs()[0].name
        scores = self._reader.run(None, {name: image.transpose(2, 0, 1)[None]})[0][0]
        return decode(scores, self._characters)


def find_boxes(chances: numpy.ndarray) -> list[tuple[int, int, int, int]]:
    """Return (left, top, right, bottom) of horizontal lines in a text probability map."""
    import numpy

    height, width = chances.shape
    mask = chances > 0.3
    boxes = []
    for top, bottom in _runs(mask.sum(axis=1) >= 6, gap=1):
        size = bottom - top
        if size < 5:
            continue
        for left, right in _runs(mask[top:bottom].any(axis=0), gap=size * 2):
            part = mask[top:bottom, left:right]
            if right - left < size or chances[top:bottom, left:right][part].mean() < 0.5:
                continue
            rows = numpy.flatnonzero(part.any(axis=1))
            first, last = top + int(rows[0]), top + int(rows[-1]) + 1
            # The model marks the core of the text. Reading is most accurate with the full
            # outline and some space around it; tighter crops confuse similar characters.
            across, down = round((last - first) * 0.65), round((last - first) * 0.8)
            boxes.append(
                (
                    max(0, left - across), max(0, first - down),
                    min(width, right + across), min(height, last + down),
                )
            )
    return boxes


def decode(scores: numpy.ndarray, characters: list[str]) -> tuple[str, float]:
    """Greedy CTC decoding: merge repeats and drop blanks."""
    best, confidence = scores.argmax(axis=1), scores.max(axis=1)
    text, used, previous = [], [], 0
    for index, value in zip(best.tolist(), confidence.tolist(), strict=True):
        if index != previous and index != 0:
            text.append(characters[index])
            used.append(value)
        previous = index
    return "".join(text), sum(used) / len(used) if used else 0.0


def resize(image: numpy.ndarray, height: int, width: int) -> numpy.ndarray:
    """Bilinear resize."""
    import numpy

    def positions(old: int, new: int) -> tuple[Any, Any, Any]:
        at = numpy.clip((numpy.arange(new) + 0.5) * old / new - 0.5, 0, old - 1)
        low = at.astype(int)
        return low, numpy.minimum(low + 1, old - 1), (at - low).astype(numpy.float32)

    top, bottom, down = positions(image.shape[0], height)
    left, right, across = positions(image.shape[1], width)
    down, across = down[:, None, None], across[None, :, None]
    upper = image[top][:, left] * (1 - across) + image[top][:, right] * across
    lower = image[bottom][:, left] * (1 - across) + image[bottom][:, right] * across
    return upper * (1 - down) + lower * down


def build_captions(
    frames: list[list[TextLine]], frames_per_second: float, duration: float
) -> list[Segment]:
    """Keep the text at the usual subtitle position and time each change of it."""
    position = _subtitle_position(frames)
    if position is None:
        return []
    middle, height = position
    captions: list[_Caption] = []
    for number, lines in enumerate(frames):
        shown = sorted(
            (
                line
                for line in lines
                if line.confidence >= MIN_CONFIDENCE and _is_subtitle(line, middle, height)
            ),
            key=lambda line: (round(line.middle / height), line.left),
        )
        if not shown:
            continue
        text = " ".join(line.text for line in shown)
        confidence = min(line.confidence for line in shown)
        last = captions[-1] if captions else None
        # One unreadable sample must not split a caption.
        if last and number - last.last <= 2 and _similar(text, last.readings[-1][0]):
            last.last = number
            last.readings.append((text, confidence))
        else:
            captions.append(_Caption(number, number, [(text, confidence)]))

    step = 1 / frames_per_second
    kept = [
        item
        for item in captions
        if len(item.readings) >= MIN_SAMPLES
        and (item.last - item.first) * step <= MAX_CAPTION_SECONDS
    ]
    segments: list[Segment] = []
    for index, item in enumerate(kept):
        start = max(0.0, item.first * step - step / 2)
        end = min(duration, item.last * step + step / 2)
        if index + 1 < len(kept):
            end = min(end, max(start, kept[index + 1].first * step - step / 2))
        segments.append(Segment(round(start, 3), round(end, 3), item.best()))
    return segments


def build_covers(
    frames: list[list[TextLine]], frames_per_second: float, duration: float
) -> list[Cover]:
    """Return the areas to hide, slightly longer than the text was seen."""
    position = _subtitle_position(frames)
    if position is None:
        return []
    step = 1 / frames_per_second
    # Each entry holds the first and last sample and the box [left, top, right, bottom].
    groups: list[tuple[list[int], list[float]]] = []
    for number, lines in enumerate(frames):
        shown = [line for line in lines if _is_subtitle(line, *position)]
        if not shown:
            continue
        box = [
            min(line.left for line in shown), min(line.top for line in shown),
            max(line.right for line in shown), max(line.bottom for line in shown),
        ]
        if groups:
            samples, last = groups[-1]
            moved = max(abs(box[0] - last[0]), abs(box[2] - last[2]))
            if number - samples[1] <= 2 and moved < 0.04:
                samples[1] = number
                last[:] = [*map(min, box[:2], last[:2]), *map(max, box[2:], last[2:])]
                continue
        groups.append(([number, number], box))

    def in_frame(value: float) -> float:
        return BAND_TOP + value * (1 - BAND_TOP)

    # Text appears somewhere between two samples, so include one more on both sides.
    return [
        Cover(
            round(max(0.0, (first - 1) * step), 3),
            round(min(duration, (last + 1) * step), 3),
            left, in_frame(top), right, in_frame(bottom),
        )
        for (first, last), (left, top, right, bottom) in groups
    ]


def _subtitle_position(frames: list[list[TextLine]]) -> tuple[float, float] | None:
    """Find the height at which the most different texts appear.

    Logos and channel names stay the same, so they count once.
    """
    lines = [line for frame in frames for line in frame if line.confidence >= MIN_CONFIDENCE]
    if not lines:
        return None

    def near(candidate: TextLine) -> list[TextLine]:
        reach = candidate.height * 0.3
        return [line for line in lines if abs(line.middle - candidate.middle) <= reach]

    # Positions repeat from frame to frame, so checking one line per position is enough.
    candidates = {round(line.middle, 2): line for line in lines}.values()
    best = max(candidates, key=lambda line: len({other.text for other in near(line)}))
    group = near(best)
    middles = sorted(line.middle for line in group)
    heights = sorted(line.height for line in group)
    return middles[len(middles) // 2], heights[len(heights) // 2]


def _is_subtitle(line: TextLine, middle: float, height: float) -> bool:
    return (
        abs(line.middle - middle) < height * 1.1  # Allows a second line of text.
        and 0.6 < line.height / height < 1.6
    )


def _similar(first: str, second: str) -> bool:
    return SequenceMatcher(None, first, second, autojunk=False).ratio() >= SAME_TEXT


def _runs(flags: Any, gap: int) -> list[tuple[int, int]]:
    """Return [start, end) of true stretches, joining those separated by at most ``gap``."""
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index, flag in enumerate([*flags.tolist(), False]):
        if flag and start is None:
            start = index
        elif not flag and start is not None:
            if runs and start - runs[-1][1] <= gap:
                runs[-1] = (runs[-1][0], index)
            else:
                runs.append((start, index))
            start = None
    return runs


def _sample_frames(
    video: Path, info: media.VideoInfo, duration: float
) -> Iterator[numpy.ndarray]:
    import numpy

    width = 640 if info.height > info.width else 832
    full_height = round(info.height * width / info.width)
    top = round(full_height * BAND_TOP)
    height = full_height - top
    command = [
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(video), "-t", f"{duration:.3f}", "-an",
        "-vf", f"fps={FRAMES_PER_SECOND},scale={width}:{full_height},crop={width}:{height}:0:{top}",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except FileNotFoundError as exc:
        raise FfmpegMissingError("Missing ffmpeg. Install FFmpeg and add it to PATH.") from exc
    assert process.stdout is not None
    size = width * height * 3
    try:
        while len(data := process.stdout.read(size)) == size:
            yield numpy.frombuffer(data, numpy.uint8).reshape(height, width, 3)
        if process.wait() != 0:
            raise DubbingError("ffmpeg could not read the frames of this video.")
    finally:
        process.kill()
        process.wait()
        process.stdout.close()
