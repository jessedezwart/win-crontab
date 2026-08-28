# win-crontab

`crontab -l` and `crontab -e` on Windows. Jobs live in `%USERPROFILE%\.crontab`
using ordinary cron syntax; saving the file syncs it into Windows Task
Scheduler. Every generated task is named `cron-<command>-<id>`, so the tool
knows exactly which tasks it owns and which to update or delete.

## Install

```powershell
uv tool install .
```

That puts `crontab.exe` on your PATH (`~\.local\bin`). If the shell can't find
it afterwards, run `uv tool update-shell` and open a new terminal.

## Use

```powershell
crontab -e          # edit the crontab, then sync on save
crontab -l          # print the crontab
crontab -n -e       # edit and preview the sync without applying it
crontab -s          # re-apply ~/.crontab to Task Scheduler
crontab -s -f       # rebuild every task, even ones that look current
crontab -t          # list the cron-* tasks that are registered
crontab -r          # delete the crontab and every task it created
crontab jobs.txt    # install a crontab from a file ("-" reads stdin)
```

`-e` opens `$env:VISUAL`, then `$env:EDITOR`, then Notepad. If the edited text
doesn't parse, nothing is installed and you're offered another go.

## Syntax

```
minute  hour  day-of-month  month  day-of-week   command
0-59    0-23  1-31          1-12   0-6 (0=Sun)
```

`*`, lists (`1,15`), ranges (`9-17`), steps (`*/5`, `9-17/2`) and names
(`JAN`-`DEC`, `SUN`-`SAT`) all work, as do the `@hourly`, `@daily`, `@weekly`,
`@monthly`, `@yearly` and `@reboot` shortcuts. As in cron, a restricted
day-of-month *and* day-of-week means "either", not "both".

Lines of the form `NAME=value` set an environment variable for the jobs below
them, and `%NAME%` in a later command is replaced with its value. Variables the
crontab doesn't define — `%USERPROFILE%`, `%DATE%` and so on — are left alone
and expand when the job runs. Comments start with `#`.

```cron
# every 15 minutes
*/15 * * * *    echo ping >> "%USERPROFILE%\ping.log"

# weekday mornings
0 9 * * 1-5     powershell -File "%USERPROFILE%\morning.ps1"

# first of the month, 3:30am
30 3 1 * *      "C:\tools\backup.exe" --quiet
```

## How it maps onto Task Scheduler

One crontab line becomes one task, which may carry several triggers — Task
Scheduler has no single trigger as expressive as a cron expression.

| Cron | Trigger |
| --- | --- |
| `*/5 * * * *` | daily at 00:00, repeating every 5 minutes for 1 day |
| `*/10 9-17 * * *` | one trigger per hour, repeating every 10 minutes |
| `0 9,17 * * *` | two daily triggers |
| `0 9 * * 1-5` | weekly on Mon–Fri |
| `0 4 1,15 * *` | monthly on the 1st and 15th |
| `0 4 * JAN MON` | monthly-day-of-week, January only |
| `@reboot` | at logon (see below) |

Commands run through `cmd.exe` from your home directory, as you, whether or not
you're logged in — but only while the machine is on. Task Scheduler catches up
on missed runs when the machine comes back.

Output is not captured. Redirect it yourself if you want to keep it:

```cron
0 * * * *   mytool.exe >> "%USERPROFILE%\mytool.log" 2>&1
```

### Two things that need administrator rights

- **`@reboot` runs at logon, not at boot.** A real boot trigger requires an
  elevated process to register, so this maps to a logon trigger for your user
  instead.
- Registering tasks that run as another user, or with highest privileges, is
  likewise out of scope. Everything here works from an ordinary shell.

Use `-f` after upgrading win-crontab, or if a task was edited by hand in
Task Scheduler and you want the crontab to win.

## Development

```powershell
uv run python -m pytest
```
