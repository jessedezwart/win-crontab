from win_crontab import tasks
from win_crontab.parser import parse_line

USER = "TESTPC\tester"


def job(line, lineno=1, env=None):
    return parse_line(line, lineno, env or {})


def test_xml_is_wellformed_and_runs_the_command():
    import xml.etree.ElementTree as ET

    xml = tasks.build_xml(job("0 2 * * * echo hi"), USER)
    root = ET.fromstring(xml)
    ns = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
    args = root.find(f"{ns}Actions/{ns}Exec/{ns}Arguments").text
    assert args == "/c echo hi"


def test_xml_escapes_shell_metacharacters():
    xml = tasks.build_xml(job('0 2 * * * echo "a & b" > out.txt'), USER)
    assert "&amp;" in xml and "&gt;" in xml and "&quot;" in xml
    import xml.etree.ElementTree as ET

    ET.fromstring(xml)  # must still parse


def test_environment_lines_become_set_commands():
    xml = tasks.build_xml(job("0 2 * * * run.exe", env={"FOO": "bar"}), USER)
    assert 'set &quot;FOO=bar&quot; &amp;&amp; run.exe' in xml


def test_plan_detects_additions():
    a = job("0 1 * * * a.exe")
    plan = tasks.plan([a], [])
    assert plan.added == [a]
    assert not plan.changed and not plan.removed


def test_plan_detects_removals():
    plan = tasks.plan([], ["cron-old-11223344"])
    assert plan.removed == ["cron-old-11223344"]
    assert not plan.added


def test_plan_detects_unchanged():
    a = job("0 1 * * * a.exe")
    plan = tasks.plan([a], [a.task_name])
    assert plan.unchanged == [a]
    assert plan.empty


def test_plan_reports_a_reschedule_as_a_change_not_add_plus_remove():
    before = job("0 1 * * * a.exe")
    after = job("0 2 * * * a.exe")
    plan = tasks.plan([after], [before.task_name])
    assert plan.changed == [(before.task_name, after)]
    assert not plan.added and not plan.removed


def test_plan_does_not_pair_unrelated_jobs_that_share_a_slug():
    before = job("@reboot echo started")
    after = job("0 0 * * 0 echo something-else")
    assert before.slug == after.slug == "echo"
    plan = tasks.plan([after], [before.task_name])
    assert plan.added == [after]
    assert plan.removed == [before.task_name]
    assert not plan.changed


def test_plan_pairs_a_reschedule_of_an_identical_command():
    before = job("0 1 * * * same.exe --flag")
    after = job("0 2 * * * same.exe --flag")
    assert before.command_key == after.command_key
    assert before.key != after.key


def test_plan_summary():
    a = job("0 1 * * * a.exe")
    plan = tasks.plan([a], ["cron-old-11223344"])
    assert "1 added" in plan.summary()
    assert "1 removed" in plan.summary()


def test_crontab_variables_are_substituted_into_the_command():
    # cmd would expand %GREETING% before `set` ran, so we do it ourselves.
    assert tasks.expand_vars("echo %GREETING%", {"GREETING": "hi"}) == "echo hi"
    assert tasks.expand_vars("echo %greeting%", {"GREETING": "hi"}) == "echo hi"


def test_unknown_variables_are_left_for_cmd_to_expand():
    assert tasks.expand_vars("echo %TIME%", {"FOO": "bar"}) == "echo %TIME%"
    assert tasks.expand_vars("echo %TIME%", {}) == "echo %TIME%"


def test_longer_variable_names_win():
    env = {"LOG": "a", "LOGDIR": "b"}
    assert tasks.expand_vars("%LOGDIR%", env) == "b"


def test_command_still_sets_the_variable_for_child_processes():
    xml = tasks.build_xml(job("0 2 * * * run.exe %FOO%", env={"FOO": "bar"}), USER)
    assert 'set &quot;FOO=bar&quot; &amp;&amp; run.exe bar' in xml
