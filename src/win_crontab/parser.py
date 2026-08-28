"""Parse crontab text into Job objects."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

MONTH_NAMES = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
DOW_NAMES = {
    "sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6,
}

# @reboot is handled separately: it becomes a logon trigger, not a calendar one.
SPECIALS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

ENV_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")

# name, low, high, alias table
FIELD_SPECS = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day", 1, 31, {}),
    ("month", 1, 12, MONTH_NAMES),
    ("weekday", 0, 7, DOW_NAMES),
)


class CronError(ValueError):
    """A problem with a single crontab line."""

    def __init__(self, message: str, lineno: int | None = None, line: str = ""):
        self.message = message
        self.lineno = lineno
        self.line = line
        super().__init__(str(self))

    def __str__(self) -> str:
        if self.lineno is None:
            return self.message
        return f"line {self.lineno}: {self.message}"


@dataclass(frozen=True)
class CronField:
    name: str
    values: tuple[int, ...]
    wildcard: bool

    def __contains__(self, value: int) -> bool:
        return value in self.values


@dataclass
class Job:
    lineno: int
    schedule: str
    command: str
    env: dict[str, str] = field(default_factory=dict)
    reboot: bool = False
    minute: CronField | None = None
    hour: CronField | None = None
    day: CronField | None = None
    month: CronField | None = None
    weekday: CronField | None = None

    @property
    def command_key(self) -> str:
        """Identity of the command alone, so a reschedule can be recognised."""
        return _digest(self.command)

    @property
    def key(self) -> str:
        """Full identity: changes whenever anything about the job changes."""
        env = ";".join(f"{k}={v}" for k, v in sorted(self.env.items()))
        return _digest(f"{self.schedule}\0{self.command}\0{env}")

    @property
    def slug(self) -> str:
        return _slug(self.command)

    @property
    def task_name(self) -> str:
        # Both hashes are in the name so a diff against Task Scheduler needs
        # nothing but the task names: the first says which job this is, the
        # second says whether it still matches the crontab.
        return f"cron-{self.slug}-{self.command_key}-{self.key}"

    @property
    def source_line(self) -> str:
        return f"{self.schedule} {self.command}"


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:6]


def _slug(command: str) -> str:
    """A short readable label derived from the command's program name."""
    token = command.strip().split()[0] if command.strip() else ""
    token = token.strip('"').strip("'")
    token = re.split(r"[\\/]", token)[-1]
    token = re.sub(r"\.[A-Za-z0-9]{1,4}$", "", token)
    token = re.sub(r"[^A-Za-z0-9_-]+", "-", token).strip("-").lower()
    return token[:28] or "job"


def _resolve(token: str, name: str, lo: int, hi: int, aliases: dict[str, int]) -> int:
    token = token.strip()
    if not token:
        raise CronError(f"empty value in {name} field")
    key = token.lower()
    if key in aliases:
        return aliases[key]
    if not re.fullmatch(r"\d+", token):
        raise CronError(f"{name}: {token!r} is not a valid value")
    value = int(token)
    if not lo <= value <= hi:
        raise CronError(f"{name}: {value} out of range {lo}-{hi}")
    return value


def parse_field(spec: str, name: str, lo: int, hi: int, aliases: dict[str, int]) -> CronField:
    spec = spec.strip()
    if not spec:
        raise CronError(f"empty {name} field")
    wildcard = spec in ("*", "?")
    values: set[int] = set()

    for part in spec.split(","):
        part = part.strip()
        if not part:
            raise CronError(f"{name}: empty list entry")
        base, sep, step_text = part.partition("/")
        step = 1
        if sep:
            if not re.fullmatch(r"\d+", step_text.strip()):
                raise CronError(f"{name}: {step_text!r} is not a valid step")
            step = int(step_text)
            if step < 1:
                raise CronError(f"{name}: step must be >= 1")
        base = base.strip()

        if base in ("*", "?"):
            start, end = lo, hi
        elif "-" in base[1:]:
            head, _, tail = base[1:].partition("-")
            start = _resolve(base[0] + head, name, lo, hi, aliases)
            end = _resolve(tail, name, lo, hi, aliases)
        else:
            start = _resolve(base, name, lo, hi, aliases)
            end = start if not sep else hi

        if start <= end:
            span = range(start, end + 1)
        else:  # wrap-around range, e.g. 22-2
            span = list(range(start, hi + 1)) + list(range(lo, end + 1))
        values.update(v for i, v in enumerate(span) if i % step == 0)

    if not values:
        raise CronError(f"{name}: matches nothing")
    if name == "weekday":
        values = {0 if v == 7 else v for v in values}
    return CronField(name, tuple(sorted(values)), wildcard)


def parse_line(line: str, lineno: int, env: dict[str, str]) -> Job:
    """Parse one schedule line. `env` is the environment in effect at this point."""
    text = line.strip()
    if text.startswith("@"):
        parts = text.split(None, 1)
        keyword = parts[0].lower()
        command = parts[1].strip() if len(parts) > 1 else ""
        if not command:
            raise CronError(f"{keyword} has no command", lineno, line)
        if keyword == "@reboot":
            return Job(lineno, "@reboot", command, dict(env), reboot=True)
        if keyword not in SPECIALS:
            raise CronError(f"unknown shortcut {parts[0]!r}", lineno, line)
        schedule = SPECIALS[keyword]
        fields = schedule.split()
        display = keyword
    else:
        parts = text.split(None, 5)
        if len(parts) < 6:
            raise CronError(
                "expected 5 schedule fields followed by a command", lineno, line
            )
        fields = parts[:5]
        command = parts[5].strip()
        display = " ".join(fields)

    if not command:
        raise CronError("no command to run", lineno, line)

    parsed: dict[str, CronField] = {}
    for value, (name, lo, hi, aliases) in zip(fields, FIELD_SPECS):
        try:
            parsed[name] = parse_field(value, name, lo, hi, aliases)
        except CronError as exc:
            raise CronError(exc.message, lineno, line) from None

    return Job(lineno, display, command, dict(env), reboot=False, **parsed)


def parse(text: str) -> tuple[list[Job], list[CronError]]:
    """Parse a whole crontab. Returns (jobs, errors); never raises on bad lines."""
    jobs: list[Job] = []
    errors: list[CronError] = []
    env: dict[str, str] = {}

    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if not line.startswith("@"):
            match = ENV_RE.match(line)
            if match:
                value = match.group(2).strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                env[match.group(1)] = value
                continue
        try:
            jobs.append(parse_line(raw, lineno, env))
        except CronError as exc:
            errors.append(exc)

    seen: dict[str, Job] = {}
    for job in jobs:
        if job.key in seen:
            errors.append(
                CronError(
                    f"duplicate of line {seen[job.key].lineno}", job.lineno, job.source_line
                )
            )
        seen[job.key] = job

    return jobs, errors
