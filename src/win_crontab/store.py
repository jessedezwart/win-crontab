"""The ~/.crontab file itself."""

from __future__ import annotations

import os
from pathlib import Path

TEMPLATE = r"""# Windows crontab -- edit with `crontab -e`, show with `crontab -l`.
#
# One job per line:
#
#   minute  hour  day-of-month  month  day-of-week   command
#   0-59    0-23  1-31          1-12   0-6 (0=Sun)
#
# Use * for "every", a,b for lists, a-b for ranges and */n for steps.
# Month and weekday also accept names: JAN-DEC, SUN-SAT.
#
# Shortcuts: @hourly @daily @weekly @monthly @yearly
#            @reboot   (runs at logon -- a true boot trigger needs admin)
#
# Commands run through cmd.exe from your home directory. Redirect output
# yourself if you want to keep it, e.g. >> "%USERPROFILE%\job.log" 2>&1
#
# Examples:
#   */15 * * * *    echo ping >> "%USERPROFILE%\ping.log"
#   0 9 * * 1-5     powershell -File "%USERPROFILE%\morning.ps1"
#   30 3 1 * *      "C:\tools\backup.exe" --quiet
#   @reboot         "C:\tools\sync.exe"
#
# Saving syncs this file to Windows Task Scheduler, where each job appears
# as a task named cron-<command>-<id>. Tasks removed here are deleted there.
"""


def path() -> Path:
    override = os.environ.get("WIN_CRONTAB_FILE")
    if override:
        return Path(override)
    return Path.home() / ".crontab"


def exists() -> bool:
    return path().is_file()


def read() -> str:
    if not exists():
        return ""
    return path().read_text(encoding="utf-8")


def write(text: str) -> None:
    if text and not text.endswith("\n"):
        text += "\n"
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\r\n")
