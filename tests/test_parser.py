import pytest

from win_crontab.parser import CronError, parse, parse_field, parse_line

FIELD = dict(name="minute", lo=0, hi=59, aliases={})


def values(spec, name="minute", lo=0, hi=59, aliases=None):
    return parse_field(spec, name, lo, hi, aliases or {}).values


def test_wildcard_covers_range():
    assert values("*") == tuple(range(60))
    assert parse_field("*", "minute", 0, 59, {}).wildcard


def test_lists_ranges_and_steps():
    assert values("5") == (5,)
    assert values("1,2,3") == (1, 2, 3)
    assert values("10-13") == (10, 11, 12, 13)
    assert values("*/15") == (0, 15, 30, 45)
    assert values("10-20/5") == (10, 15, 20)
    assert values("5/20") == (5, 25, 45)
    assert values("0,30,45") == (0, 30, 45)


def test_wrapping_range():
    assert values("22-2", "hour", 0, 23) == (0, 1, 2, 22, 23)


def test_names_are_accepted():
    from win_crontab.parser import DOW_NAMES, MONTH_NAMES

    assert values("MON-FRI", "weekday", 0, 7, DOW_NAMES) == (1, 2, 3, 4, 5)
    assert values("jan,jul", "month", 1, 12, MONTH_NAMES) == (1, 7)


def test_sunday_seven_normalises_to_zero():
    from win_crontab.parser import DOW_NAMES

    assert values("7", "weekday", 0, 7, DOW_NAMES) == (0,)
    assert values("0,7", "weekday", 0, 7, DOW_NAMES) == (0,)


@pytest.mark.parametrize("spec", ["", "99", "abc", "1-", "*/0", "1,,2", "5-99"])
def test_bad_fields_rejected(spec):
    with pytest.raises(CronError):
        values(spec)


def test_parse_line_splits_command():
    job = parse_line("*/5 * * * * echo hello world", 1, {})
    assert job.command == "echo hello world"
    assert job.minute.values == (0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55)
    assert job.hour.wildcard


def test_shortcuts():
    job = parse_line("@daily backup.cmd", 1, {})
    assert job.schedule == "@daily"
    assert job.minute.values == (0,)
    assert job.hour.values == (0,)

    reboot = parse_line("@reboot sync.exe", 1, {})
    assert reboot.reboot
    assert reboot.command == "sync.exe"


def test_missing_command_is_an_error():
    with pytest.raises(CronError):
        parse_line("* * * * *", 1, {})
    with pytest.raises(CronError):
        parse_line("@daily", 1, {})


def test_parse_skips_comments_and_blanks():
    jobs, errors = parse("# comment\n\n  \n0 1 * * * a.exe\n")
    assert not errors
    assert len(jobs) == 1
    assert jobs[0].lineno == 4


def test_environment_lines_attach_to_later_jobs():
    jobs, errors = parse('FOO="bar baz"\n0 1 * * * a.exe\n')
    assert not errors
    assert jobs[0].env == {"FOO": "bar baz"}


def test_errors_are_collected_not_raised():
    jobs, errors = parse("nonsense\n0 1 * * * ok.exe\n")
    assert len(jobs) == 1
    assert len(errors) == 1
    assert errors[0].lineno == 1


def test_duplicate_lines_reported():
    jobs, errors = parse("0 1 * * * a.exe\n0 1 * * * a.exe\n")
    assert len(errors) == 1
    assert "duplicate" in errors[0].message


def test_task_name_is_stable_and_descriptive():
    job = parse_line(r'0 2 * * * "C:\tools\Backup.exe" --full', 1, {})
    assert job.slug == "backup"
    assert job.task_name.startswith("cron-backup-")
    assert job.task_name == parse_line(r'0 2 * * * "C:\tools\Backup.exe" --full', 9, {}).task_name


def test_task_name_changes_with_schedule():
    a = parse_line("0 2 * * * x.exe", 1, {})
    b = parse_line("0 3 * * * x.exe", 1, {})
    assert a.slug == b.slug
    assert a.task_name != b.task_name
