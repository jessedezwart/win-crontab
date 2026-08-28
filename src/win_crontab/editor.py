"""Open the user's editor on a temporary copy of the crontab."""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path


def command() -> list[str]:
    """The editor to use, as an argv prefix."""
    configured = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if not configured:
        return ["notepad.exe"]
    parts = shlex.split(configured, posix=False)
    return [p.strip('"') for p in parts] if parts else ["notepad.exe"]


def edit(target: Path) -> None:
    """Run the editor and wait for it to close."""
    argv = [*command(), str(target)]
    try:
        result = subprocess.run(argv, check=False)
    except FileNotFoundError as exc:
        raise RuntimeError(f"editor not found: {argv[0]}") from exc
    if result.returncode != 0:
        raise RuntimeError(f"{argv[0]} exited with status {result.returncode}")
