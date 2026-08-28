"""Create, delete and list the cron-* tasks in Windows Task Scheduler."""

from __future__ import annotations

import csv
import getpass
import io
import locale
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

from . import triggers
from .parser import Job

TASK_PREFIX = "cron-"

TASK_TEMPLATE = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>win-crontab</Author>
    <Description>{description}</Description>
  </RegistrationInfo>
  <Triggers>
{triggers}
  </Triggers>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{shell}</Command>
      <Arguments>{arguments}</Arguments>
      <WorkingDirectory>{workdir}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


class TaskError(RuntimeError):
    pass


def current_user() -> str:
    domain = os.environ.get("USERDOMAIN")
    user = os.environ.get("USERNAME") or getpass.getuser()
    return f"{domain}\\{user}" if domain else user


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8", locale.getpreferredencoding(False), "cp1252"):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def _schtasks(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["schtasks", *args],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        check=False,
    )


def expand_vars(command: str, env: dict[str, str]) -> str:
    """Replace %NAME% for variables set in the crontab. Others are left for cmd."""
    if not env:
        return command
    names = sorted(env, key=len, reverse=True)
    pattern = re.compile("%(" + "|".join(re.escape(n) for n in names) + ")%", re.IGNORECASE)
    lookup = {name.lower(): value for name, value in env.items()}
    return pattern.sub(lambda match: lookup[match.group(1).lower()], command)


def build_xml(job: Job, user: str | None = None) -> str:
    """Render the full task XML for a job."""
    user = user or current_user()
    shell = os.environ.get("ComSpec") or r"C:\Windows\System32\cmd.exe"
    workdir = str(Path.home())

    # cmd expands %VAR% while parsing, before any `set` on the same line runs,
    # so substitute crontab variables into the command ourselves. The `set`
    # calls stay so that child processes still see them in their environment.
    prefix = "".join(f'set "{k}={v}" && ' for k, v in sorted(job.env.items()))
    command = f"/c {prefix}{expand_vars(job.command, job.env)}"

    return TASK_TEMPLATE.format(
        description=escape(job.source_line),
        triggers=triggers.build(job, user),
        shell=escape(shell),
        arguments=escape(command, {'"': "&quot;"}),
        workdir=escape(workdir),
    )


def create(job: Job, user: str | None = None) -> None:
    """Register (or replace) the scheduled task for a job."""
    xml = build_xml(job, user)
    handle, path = tempfile.mkstemp(suffix=".xml", prefix="win-crontab-")
    os.close(handle)
    try:
        # schtasks wants UTF-16; Python's utf-16 codec writes the BOM for us.
        Path(path).write_bytes(xml.encode("utf-16"))
        result = _schtasks("/Create", "/TN", job.task_name, "/XML", path, "/F")
        if result.returncode != 0:
            message = _decode(result.stderr).strip() or _decode(result.stdout).strip()
            raise TaskError(f"could not create {job.task_name}: {message}")
    finally:
        Path(path).unlink(missing_ok=True)


def delete(name: str) -> None:
    result = _schtasks("/Delete", "/TN", name, "/F")
    if result.returncode != 0:
        message = _decode(result.stderr).strip() or _decode(result.stdout).strip()
        raise TaskError(f"could not delete {name}: {message}")


def existing() -> list[str]:
    """Names of the cron-* tasks currently registered at the library root."""
    result = _schtasks("/Query", "/FO", "CSV", "/NH")
    if result.returncode != 0:
        message = _decode(result.stderr).strip() or _decode(result.stdout).strip()
        raise TaskError(f"could not query Task Scheduler: {message}")

    names: set[str] = set()
    for row in csv.reader(io.StringIO(_decode(result.stdout))):
        if not row:
            continue
        name = row[0].strip()
        # Root-level tasks look like "\cron-backup-a1b2c3-d4e5f6".
        if name.count("\\") == 1 and name.startswith("\\" + TASK_PREFIX):
            names.add(name[1:])
    return sorted(names)


@dataclass
class Plan:
    """What syncing the crontab to Task Scheduler would do."""

    added: list[Job] = field(default_factory=list)
    changed: list[tuple[str, Job]] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unchanged: list[Job] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.added or self.changed or self.removed)

    def summary(self) -> str:
        bits = []
        if self.added:
            bits.append(f"{len(self.added)} added")
        if self.changed:
            bits.append(f"{len(self.changed)} changed")
        if self.removed:
            bits.append(f"{len(self.removed)} removed")
        if self.unchanged:
            bits.append(f"{len(self.unchanged)} unchanged")
        return ", ".join(bits) or "nothing to do"


def _identity(task_name: str) -> str:
    """cron-backup-a1b2c3-d4e5f6 -> cron-backup-a1b2c3 (which job this is)."""
    return task_name.rsplit("-", 1)[0]


def plan(jobs: list[Job], present: list[str], force: bool = False) -> Plan:
    """Diff the desired jobs against the tasks that already exist.

    With `force`, tasks that already match are rewritten anyway, which repairs
    ones edited by hand in Task Scheduler or left over from an older version.
    """
    wanted = {job.task_name: job for job in jobs}
    have = set(present)

    result = Plan()
    matching = sorted(wanted.keys() & have)
    if force:
        result.changed = [(name, wanted[name]) for name in matching]
    else:
        result.unchanged = [wanted[n] for n in matching]

    new_names = sorted(wanted.keys() - have)
    gone = sorted(have - wanted.keys())

    # Same command, different schedule: an edit of one job, not add plus remove.
    leftover = list(gone)
    for name in new_names:
        job = wanted[name]
        identity = _identity(name)
        match = next((old for old in leftover if _identity(old) == identity), None)
        if match:
            leftover.remove(match)
            result.changed.append((match, job))
        else:
            result.added.append(job)

    result.removed = leftover
    return result


def apply(plan_: Plan, user: str | None = None) -> None:
    """Carry out a plan. Replacements are created before the old task is dropped."""
    user = user or current_user()
    for job in plan_.added:
        create(job, user)
    for old_name, job in plan_.changed:
        create(job, user)
        if old_name != job.task_name:
            delete(old_name)
    for name in plan_.removed:
        delete(name)
