"""FFmpeg operations used by the dubbing pipeline."""

from __future__ import annotations

import json
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path

from video_downloader.dubbing.models import Cover, Placement
from video_downloader.dubbing.subtitles import to_cover_mask
from video_downloader.errors import DubbingError, FfmpegMissingError

VOICE_RATE = 24_000
_TRIM_START = "silenceremove=start_periods=1:start_threshold=-50dB"
_FFMPEG = ["ffmpeg", "-nostdin", "-v", "error", "-y"]


@dataclass(frozen=True, slots=True)
class VideoInfo:
    width: int
    height: int
    duration: float
    has_audio: bool


def inspect_video(path: Path) -> VideoInfo:
    command = ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]
    payload = json.loads(_run(command))
    streams = payload.get("streams") or []
    video = next((item for item in streams if item.get("codec_type") == "video"), None)
    if video is None:
        raise DubbingError(f"No video stream found in: {path}")
    width, height = int(video["width"]), int(video["height"])
    rotation = next(
        (item["rotation"] for item in video.get("side_data_list") or [] if "rotation" in item), 0
    )
    if abs(int(rotation)) % 180 == 90:
        width, height = height, width
    return VideoInfo(
        width=width,
        height=height,
        duration=float(payload["format"]["duration"]),
        has_audio=any(item.get("codec_type") == "audio" for item in streams),
    )


def extract_audio(video: Path, target: Path, duration: float) -> None:
    """Write the 16 kHz mono audio expected by Whisper."""
    _run([*_FFMPEG, "-i", str(video), "-t", f"{duration:.3f}", "-vn", "-ac", "1",
          "-ar", "16000", str(target)])


def trim_silence(source: Path, target: Path) -> float:
    """Convert a voice clip to WAV without edge silence and return its duration."""
    audio_filter = f"{_TRIM_START},areverse,{_TRIM_START},areverse"
    _run([*_FFMPEG, "-i", str(source), "-af", audio_filter, "-ac", "1",
          "-ar", str(VOICE_RATE), "-c:a", "pcm_s16le", str(target)])
    with wave.open(str(target), "rb") as clip:
        return clip.getnframes() / clip.getframerate()


def build_voice_track(
    clips: list[Path], placements: list[Placement], target: Path, duration: float
) -> None:
    """Write one WAV of exactly ``duration`` seconds with every clip at its place."""
    total_frames = round(duration * VOICE_RATE)
    written = 0
    with wave.open(str(target), "wb") as track:
        track.setnchannels(1)
        track.setsampwidth(2)
        track.setframerate(VOICE_RATE)
        for clip, placement in zip(clips, placements, strict=True):
            start = min(round(placement.start * VOICE_RATE), total_frames)
            if start > written:
                track.writeframes(bytes(2 * (start - written)))
                written = start
            pcm = _run_bytes(
                [*_FFMPEG, "-i", str(clip), "-af", f"atempo={placement.tempo:.4f}",
                 "-f", "s16le", "-ac", "1", "-ar", str(VOICE_RATE), "-"]
            )
            pcm = pcm[: 2 * (total_frames - written)]
            track.writeframes(pcm)
            written += len(pcm) // 2
        track.writeframes(bytes(2 * (total_frames - written)))


def render_video(
    video: Path,
    target: Path,
    work_dir: Path,
    duration: float,
    subtitles: str | None,
    voice_track: Path | None,
    original_volume: float,
    has_audio: bool,
    covers: list[Cover] | None = None,
) -> None:
    """Burn subtitles and mix the voice over the lowered original audio."""
    # Running inside work_dir lets the filter take a bare filename, which needs no escaping.
    filters = ["[0:v]scale=trunc(iw/2)*2:trunc(ih/2)*2[scaled]"]
    picture = "[scaled]"
    if covers:
        filters += _cover_filters(video, covers, work_dir)
        picture = "[covered]"
    filters.append(f"{picture}{f'subtitles={subtitles}' if subtitles else 'null'}[v]")
    inputs = ["-i", str(video.resolve())]
    audio_map: list[str] = []
    if voice_track:
        inputs += ["-i", str(voice_track.resolve())]
        if has_audio and original_volume > 0:
            filters.append(f"[0:a]volume={original_volume:.3f}[background]")
            filters.append(
                "[background][1:a]amix=inputs=2:duration=longest:normalize=0,"
                "alimiter=limit=0.95[a]"
            )
            audio_map = ["-map", "[a]"]
        else:
            audio_map = ["-map", "1:a"]
    elif has_audio:
        audio_map = ["-map", "0:a"]

    # Keep the real extension last so FFmpeg can still pick the MP4 container.
    partial = target.resolve().with_name(f"{target.stem}.partial{target.suffix}")
    command = [
        *_FFMPEG, *inputs, "-filter_complex", ";".join(filters), "-map", "[v]", *audio_map,
        "-t", f"{duration:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart", str(partial),
    ]
    try:
        _run(command, cwd=work_dir)
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)


def _cover_filters(video: Path, covers: list[Cover], work_dir: Path) -> list[str]:
    """Blur and darken only the covered areas, only while they are covered."""
    info = inspect_video(video)
    width, height = info.width // 2 * 2, info.height // 2 * 2
    text_height = (covers[0].bottom - covers[0].top) * height
    # Work on the strip that holds all areas; blurring whole frames would be slow.
    top = max(0, int(min(item.top for item in covers) * height - text_height * 0.3)) // 2 * 2
    bottom = min(height, int(max(item.bottom for item in covers) * height + text_height * 0.3))
    strip = max(2, (bottom - top) // 2 * 2)
    mask = to_cover_mask(covers, width, height, top, strip)
    (work_dir / "cover.ass").write_text(mask, encoding="utf-8")
    crop = f"crop={width}:{strip}:0:{top}"
    return [
        "[scaled]split=3[base][blur_in][mask_in]",
        f"[blur_in]{crop},gblur=sigma={max(4.0, text_height * 0.4):.1f}:steps=3,"
        "lutyuv=y=val*0.72[blurred]",
        f"[mask_in]{crop},drawbox=color=black:t=fill,subtitles=cover.ass,format=gray,"
        # Stretch video range to the full 0-255 so that nothing shines through.
        "lut=y='clip((val-18)*1.2,0,255)'[mask]",
        "[blurred][mask]alphamerge[patch]",
        f"[base][patch]overlay=0:{top}[covered]",
    ]


def _run(command: list[str], cwd: Path | None = None) -> str:
    return _run_bytes(command, cwd).decode("utf-8", errors="replace")


def _run_bytes(command: list[str], cwd: Path | None = None) -> bytes:
    try:
        completed = subprocess.run(command, capture_output=True, check=False, cwd=cwd)
    except FileNotFoundError as exc:
        message = f"Missing {command[0]}. Install FFmpeg and add it to PATH."
        raise FfmpegMissingError(message) from exc
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace").strip()[-600:]
        raise DubbingError(f"{command[0]} failed: {detail or 'unknown error'}")
    return completed.stdout
