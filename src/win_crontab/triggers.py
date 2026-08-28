"""Turn a parsed Job into Task Scheduler trigger XML.

Cron is more expressive than a single Task Scheduler trigger, so one job may
need several triggers. They live in one task, which keeps the mapping between a
crontab line and a scheduled task one-to-one.
"""

from __future__ import annotations

from .parser import CronError, Job

# Any date in the past works; the schedule elements decide when it actually runs.
START_DATE = "2000-01-01"

# Guard against a pathological line generating thousands of triggers.
MAX_TRIGGERS = 500

MONTH_XML = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
DOW_XML = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")


def iso_duration(minutes: int) -> str:
    if minutes >= 1440 and minutes % 1440 == 0:
        return f"P{minutes // 1440}D"
    hours, mins = divmod(minutes, 60)
    out = "PT"
    if hours:
        out += f"{hours}H"
    if mins or not hours:
        out += f"{mins}M"
    return out


def _months(job: Job) -> str:
    return "".join(f"<{MONTH_XML[m - 1]} />" for m in job.month.values)


def _days_of_month(values) -> str:
    return "".join(f"<Day>{d}</Day>" for d in values)


def _days_of_week(job: Job) -> str:
    return "".join(f"<{DOW_XML[d]} />" for d in job.weekday.values)


def _schedules(job: Job) -> list[str]:
    """The date half of the schedule, as one or more ScheduleBy* elements."""
    day_any = job.day.wildcard
    dow_any = job.weekday.wildcard
    month_any = job.month.wildcard

    if day_any and dow_any:
        if month_any:
            return ["<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>"]
        return [
            "<ScheduleByMonth>"
            f"<DaysOfMonth>{_days_of_month(range(1, 32))}</DaysOfMonth>"
            f"<Months>{_months(job)}</Months>"
            "</ScheduleByMonth>"
        ]

    by_month = (
        "<ScheduleByMonth>"
        f"<DaysOfMonth>{_days_of_month(job.day.values)}</DaysOfMonth>"
        f"<Months>{_months(job)}</Months>"
        "</ScheduleByMonth>"
    )
    # Weeks 1-4 plus Last covers every occurrence, including a 5th one.
    by_month_dow = (
        "<ScheduleByMonthDayOfWeek>"
        "<Weeks><Week>1</Week><Week>2</Week><Week>3</Week><Week>4</Week>"
        "<Week>Last</Week></Weeks>"
        f"<DaysOfWeek>{_days_of_week(job)}</DaysOfWeek>"
        f"<Months>{_months(job)}</Months>"
        "</ScheduleByMonthDayOfWeek>"
    )

    if dow_any:
        return [by_month]
    if day_any:
        if month_any:
            return [
                "<ScheduleByWeek>"
                f"<DaysOfWeek>{_days_of_week(job)}</DaysOfWeek>"
                "<WeeksInterval>1</WeeksInterval>"
                "</ScheduleByWeek>"
            ]
        return [by_month_dow]
    # Cron treats a restricted day-of-month and day-of-week as OR, so emit both.
    return [by_month, by_month_dow]


def _arithmetic_step(values: tuple[int, ...]) -> int | None:
    """The common gap between values, or None if they are not evenly spaced."""
    if len(values) < 3:
        return None
    step = values[1] - values[0]
    if any(b - a != step for a, b in zip(values, values[1:])):
        return None
    return step


def _time_slots(job: Job) -> list[tuple[int, int, tuple[int, int] | None]]:
    """(hour, minute, repetition) tuples; repetition is (interval, duration)."""
    minutes = job.minute.values
    hours = job.hour.values
    step = _arithmetic_step(minutes)

    if step:
        first, last = minutes[0], minutes[-1]
        covers_hour = first == 0 and last == 60 - step and 60 % step == 0
        if covers_hour and len(hours) == 24:
            # Every N minutes, all day: one trigger with a day-long repetition.
            return [(0, 0, (step, 1440))]
        return [(h, first, (step, last - first)) for h in hours]

    return [(h, m, None) for h in hours for m in minutes]


def _calendar_trigger(hour: int, minute: int, repetition, schedule: str) -> str:
    parts = ["      <CalendarTrigger>"]
    if repetition:
        interval, duration = repetition
        parts.append(
            "        <Repetition>"
            f"<Interval>{iso_duration(interval)}</Interval>"
            f"<Duration>{iso_duration(duration)}</Duration>"
            "<StopAtDurationEnd>false</StopAtDurationEnd>"
            "</Repetition>"
        )
    parts.append(
        f"        <StartBoundary>{START_DATE}T{hour:02d}:{minute:02d}:00</StartBoundary>"
    )
    parts.append("        <Enabled>true</Enabled>")
    parts.append(f"        {schedule}")
    parts.append("      </CalendarTrigger>")
    return "\n".join(parts)


def build(job: Job, user: str) -> str:
    """Return the inner XML of the task's <Triggers> element."""
    if job.reboot:
        # A real boot trigger needs administrator rights, so @reboot fires at
        # logon for this user instead.
        return (
            "      <LogonTrigger>\n"
            "        <Enabled>true</Enabled>\n"
            f"        <UserId>{user}</UserId>\n"
            "        <Delay>PT1M</Delay>\n"
            "      </LogonTrigger>"
        )

    schedules = _schedules(job)
    slots = _time_slots(job)
    total = len(schedules) * len(slots)
    if total > MAX_TRIGGERS:
        raise CronError(
            f"schedule needs {total} triggers, more than the {MAX_TRIGGERS} limit; "
            "split it across several lines",
            job.lineno,
            job.source_line,
        )

    return "\n".join(
        _calendar_trigger(hour, minute, repetition, schedule)
        for schedule in schedules
        for hour, minute, repetition in slots
    )
