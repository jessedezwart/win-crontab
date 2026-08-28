import re

import pytest

from win_crontab import triggers
from win_crontab.parser import CronError, parse_line

USER = "TESTPC\tester"


def build(line):
    return triggers.build(parse_line(line, 1, {}), USER)


def count(xml, tag="CalendarTrigger"):
    return len(re.findall(f"<{tag}>", xml))


def test_iso_duration():
    assert triggers.iso_duration(5) == "PT5M"
    assert triggers.iso_duration(60) == "PT1H"
    assert triggers.iso_duration(90) == "PT1H30M"
    assert triggers.iso_duration(1440) == "P1D"


def test_every_minute_collapses_to_one_repeating_trigger():
    xml = build("* * * * * a.exe")
    assert count(xml) == 1
    assert "<Interval>PT1M</Interval>" in xml
    assert "<Duration>P1D</Duration>" in xml
    assert "ScheduleByDay" in xml


def test_step_minutes_all_day():
    xml = build("*/5 * * * * a.exe")
    assert count(xml) == 1
    assert "<Interval>PT5M</Interval>" in xml
    assert "T00:00:00" in xml


def test_daily_at_a_time():
    xml = build("30 3 * * * a.exe")
    assert count(xml) == 1
    assert "T03:30:00" in xml
    assert "Repetition" not in xml
    assert "ScheduleByDay" in xml


def test_multiple_hours_make_multiple_triggers():
    xml = build("0 9,17 * * * a.exe")
    assert count(xml) == 2
    assert "T09:00:00" in xml and "T17:00:00" in xml


def test_step_minutes_within_selected_hours_uses_repetition():
    xml = build("*/10 9-17 * * * a.exe")
    assert count(xml) == 9  # one per hour
    assert "<Interval>PT10M</Interval>" in xml
    assert "<Duration>PT50M</Duration>" in xml


def test_weekday_uses_weekly_schedule():
    xml = build("0 9 * * MON-FRI a.exe")
    assert "ScheduleByWeek" in xml
    for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday"):
        assert f"<{day} />" in xml
    assert "<Sunday />" not in xml


def test_day_of_month_uses_monthly_schedule():
    xml = build("0 4 1,15 * * a.exe")
    assert "ScheduleByMonth>" in xml
    assert "<Day>1</Day>" in xml and "<Day>15</Day>" in xml
    assert "<January />" in xml and "<December />" in xml


def test_month_restriction_without_day_still_covers_every_day():
    xml = build("0 4 * JAN,JUL * a.exe")
    assert "<January />" in xml and "<July />" in xml
    assert "<March />" not in xml
    assert "<Day>31</Day>" in xml


def test_day_and_weekday_both_set_is_an_or():
    xml = build("0 4 1 * SUN a.exe")
    assert "ScheduleByMonth>" in xml
    assert "ScheduleByMonthDayOfWeek>" in xml
    assert count(xml) == 2


def test_weekday_with_month_uses_month_day_of_week():
    xml = build("0 4 * JAN MON a.exe")
    assert "ScheduleByMonthDayOfWeek" in xml
    assert "<Week>Last</Week>" in xml


def test_reboot_becomes_a_logon_trigger():
    xml = build("@reboot a.exe")
    assert "<LogonTrigger>" in xml
    assert f"<UserId>{USER}</UserId>" in xml
    assert "CalendarTrigger" not in xml


def test_evenly_spaced_minutes_stay_compact():
    # */2 is compressible even though it names 30 minutes.
    minutes = ",".join(str(m) for m in range(0, 59, 2))
    assert count(build(f"{minutes} * * * * a.exe")) == 1


def test_absurd_schedule_is_rejected():
    # Unevenly spaced minutes cannot use a repetition, so this needs
    # 32 minutes x 24 hours of triggers.
    with pytest.raises(CronError):
        build("0-30,40 * * * * a.exe")
