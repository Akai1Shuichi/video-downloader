"""Download pinned model files once and verify them before use."""

from __future__ import annotations

import hashlib
import shutil
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from video_downloader.dubbing.models import StatusCallback
from video_downloader.errors import DubbingError

DEFAULT_MODEL_DIR = Path.home() / ".cache" / "video-downloader" / "models"


@dataclass(frozen=True, slots=True)
class ModelFile:
    name: str
    url: str
    sha256: str
    size_mb: int


def ensure_model(
    model: ModelFile, directory: Path = DEFAULT_MODEL_DIR, status: StatusCallback | None = None
) -> Path:
    """Return the local path of a model, downloading it when missing."""
    target = directory / model.name
    if target.is_file():
        return target
    partial = target.with_name(target.name + ".part")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if status:
            status(f"Downloading model {model.name} ({model.size_mb} MB)...")
        with urllib.request.urlopen(model.url, timeout=30) as response, partial.open("wb") as out:
            shutil.copyfileobj(response, out, 1024 * 1024)
        digest = hashlib.sha256()
        with partial.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
        if digest.hexdigest() != model.sha256:
            raise DubbingError(f"Model {model.name} is corrupted: checksum does not match.")
        partial.replace(target)
    except OSError as exc:
        raise DubbingError(f"Could not download model {model.name}: {exc}") from exc
    finally:
        partial.unlink(missing_ok=True)
    return target
