"""Settings and secrets from the environment or an ignored ``.env`` file."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
USER_FILE = Path.home() / ".config" / "video-downloader" / ".env"


def read_setting(name: str, default: str = "") -> str:
    """Return a setting; the environment wins over the ``.env`` files."""
    value = os.environ.get(name, "").strip()
    if value:
        return value
    for path in _files():
        if value := _read(path).get(name, ""):
            return value
    return default


def save_setting(name: str, value: str) -> None:
    """Store a setting where it is already defined, or in the user's own file."""
    value = value.strip()
    if any(character in value for character in "\r\n"):
        raise ValueError("a setting must be a single line")
    target = next((path for path in _files() if _read(path).get(name)), USER_FILE)
    lines = target.read_text(encoding="utf-8-sig").splitlines() if target.is_file() else []
    entry = f"{name}={value}"
    for number, line in enumerate(lines):
        if _split(line)[0] == name:
            lines[number] = entry
            break
    else:
        lines.append(entry)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".tmp")
    # Created private from the start, because the file holds keys.
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as out:
        out.write("\n".join(lines) + "\n")
    partial.replace(target)


def _files() -> tuple[Path, ...]:
    return Path.cwd() / ".env", PROJECT_ROOT / ".env", USER_FILE


def _read(path: Path) -> dict[str, str]:
    try:
        content = path.read_text(encoding="utf-8-sig")
    except OSError:
        return {}
    return dict(_split(line) for line in content.splitlines() if "=" in line)


def _split(line: str) -> tuple[str, str]:
    name, _, value = line.strip().removeprefix("export ").partition("=")
    return name.strip(), value.strip().strip("'\"")
