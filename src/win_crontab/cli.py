"""Command line entry point: crontab -l, crontab -e, and friends."""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from . import editor, store, tasks
from .parser import CronError, Job, parse

VERSION = "0.1.0"


def _err(message: str) -> None:
    print(f"crontab: {message}", file=sys.stderr)


def _report_errors(errors: list[CronError]) -> None:
    for error in errors:
        _err(str(error))
        if error.line.strip():
            print(f"    {error.line.strip()}", file=sys.stderr)


def _validate(jobs: list[Job]) -> list[CronError]:
    """Catch schedules that parse but cannot be expressed as triggers."""
    errors = []
    user = tasks.current_user()
    for job in jobs:
        try:
            tasks.build_xml(job, user)
        except CronError as exc:
            errors.append(exc)
    return errors


def _show_plan(plan: tasks.Plan) -> None:
    for job in plan.added:
        print(f"  + {job.source_line}   -> {job.task_name}")
    for old_name, job in plan.changed:
        print(f"  ~ {job.source_line}   -> {job.task_name}  (was {old_name})")
    for name in plan.removed:
        print(f"  - {name}")


def _sync(jobs: list[Job], dry_run: bool, force: bool = False) -> int:
    try:
        present = tasks.existing()
    except tasks.TaskError as exc:
        _err(str(exc))
        return 1

    plan = tasks.plan(jobs, present, force=force)
    _show_plan(plan)

    if dry_run:
        print(f"crontab: {plan.summary()} (dry run, nothing applied)")
        return 0

    try:
        tasks.apply(plan)
    except tasks.TaskError as exc:
        _err(str(exc))
        _err("Task Scheduler is now out of sync; re-run `crontab --sync`")
        return 1

    print(f"crontab: {plan.summary()}")
    return 0


def _install(text: str, dry_run: bool) -> int:
    """Validate, save to ~/.crontab, then reconcile Task Scheduler."""
    jobs, errors = parse(text)
    errors += _validate(jobs)
    if errors:
        _report_errors(errors)
        _err("crontab not installed")
        return 1

    if not dry_run:
        store.write(text)
    return _sync(jobs, dry_run)


def cmd_list(args) -> int:
    if not store.exists():
        _err(f"no crontab yet -- run `crontab -e` to create {store.path()}")
        return 1
    sys.stdout.write(store.read())
    return 0


def cmd_edit(args) -> int:
    original = store.read() or store.TEMPLATE
    workdir = Path(tempfile.mkdtemp(prefix="win-crontab-"))
    scratch = workdir / "crontab.txt"
    scratch.write_text(original, encoding="utf-8", newline="\r\n")

    while True:
        try:
            editor.edit(scratch)
        except RuntimeError as exc:
            _err(str(exc))
            shutil.rmtree(workdir, ignore_errors=True)
            return 1

        edited = scratch.read_text(encoding="utf-8")
        if edited == original:
            print("crontab: no changes")
            shutil.rmtree(workdir, ignore_errors=True)
            return 0

        jobs, errors = parse(edited)
        errors += _validate(jobs)
        if not errors:
            break

        _report_errors(errors)
        if not _ask_retry():
            _err(f"edits left in {scratch}")
            return 1

    status = _install(edited, args.dry_run)
    if status == 0:
        shutil.rmtree(workdir, ignore_errors=True)
    else:
        _err(f"edits left in {scratch}")
    return status


def _ask_retry() -> bool:
    if not sys.stdin.isatty():
        return False
    try:
        answer = input("crontab: errors above. Re-edit? [Y/n] ").strip().lower()
    except EOFError:
        return False
    return answer in ("", "y", "yes")


def cmd_remove(args) -> int:
    if args.interactive and sys.stdin.isatty():
        answer = input(f"crontab: really delete {store.path()}? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("crontab: left untouched")
            return 0

    status = _sync([], args.dry_run)
    if status == 0 and not args.dry_run:
        store.path().unlink(missing_ok=True)
    return status


def cmd_sync(args) -> int:
    jobs, errors = parse(store.read())
    errors += _validate(jobs)
    if errors:
        _report_errors(errors)
        return 1
    return _sync(jobs, args.dry_run, force=args.force)


def cmd_tasks(args) -> int:
    try:
        present = tasks.existing()
    except tasks.TaskError as exc:
        _err(str(exc))
        return 1
    if not present:
        print("crontab: no cron-* tasks registered")
        return 0
    for name in present:
        print(name)
    return 0


def cmd_file(args) -> int:
    if args.file == "-":
        return _install(sys.stdin.read(), args.dry_run)
    source = Path(args.file)
    if not source.is_file():
        _err(f"cannot read {source}")
        return 1
    return _install(source.read_text(encoding="utf-8"), args.dry_run)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="crontab",
        description="Manage scheduled jobs on Windows using crontab syntax. "
        "Jobs are stored in ~/.crontab and mirrored into Task Scheduler "
        "as tasks named cron-*.",
        epilog="With no option, FILE replaces the current crontab ('-' reads stdin).",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("-l", "--list", action="store_true", help="show the crontab")
    group.add_argument("-e", "--edit", action="store_true", help="edit the crontab")
    group.add_argument("-r", "--remove", action="store_true",
                       help="delete the crontab and all its tasks")
    group.add_argument("-s", "--sync", action="store_true",
                       help="re-apply the crontab to Task Scheduler")
    group.add_argument("-t", "--tasks", action="store_true",
                       help="list the registered cron-* tasks")
    parser.add_argument("-i", "--interactive", action="store_true",
                        help="ask before removing (with -r)")
    parser.add_argument("-n", "--dry-run", action="store_true",
                        help="show what would change without touching anything")
    parser.add_argument("-f", "--force", action="store_true",
                        help="with -s, rewrite every task even if it looks current")
    parser.add_argument("-V", "--version", action="version",
                        version=f"win-crontab {VERSION}")
    parser.add_argument("file", nargs="?", help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        _err("this tool only works on Windows")
        return 1

    if args.list:
        return cmd_list(args)
    if args.edit:
        return cmd_edit(args)
    if args.remove:
        return cmd_remove(args)
    if args.sync:
        return cmd_sync(args)
    if args.tasks:
        return cmd_tasks(args)
    if args.file:
        return cmd_file(args)

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
