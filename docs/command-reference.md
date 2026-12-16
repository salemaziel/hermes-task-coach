# Command reference

[Back to the README](../README.md)

These are the commands Hermes runs on your behalf, plus details for direct use
and troubleshooting. For conversational setup, ask Hermes: “Set up Task Coach.”

## Running the helper

The helper is `<skill_dir>/scripts/task-coach.py` in the installed skill; use the real
directory Hermes reports and quote paths with spaces. Task data lives outside the skill
directory, so replacing or reinstalling the skill does not delete tasks.

## Initialize and configure

```sh
python3 "<skill_dir>/scripts/task-coach.py" init
python3 "<skill_dir>/scripts/task-coach.py" setup
```

`init` creates an empty store with defaults; `setup` validates and saves
preferences. Neither schedules nor sends anything. For prompts, run
`setup --interactive` on a fresh directory, or `setup --update --interactive` to
edit saved settings; blank answers keep the current values.

## First task

```sh
python3 "<skill_dir>/scripts/task-coach.py" init
python3 "<skill_dir>/scripts/task-coach.py" setup
python3 "<skill_dir>/scripts/task-coach.py" add "Clear the kitchen table" \
  --notes "Start with the papers"
python3 "<skill_dir>/scripts/task-coach.py" list
python3 "<skill_dir>/scripts/task-coach.py" show 1
```

`add` prints the new task ID. Use that ID for `show`; the example assumes a
fresh, empty store. Commands print JSON so tools can read them, and Hermes
translates results into conversation. You can also just tell Hermes what you
want to do and let it run these commands for you.

## Daily use

```sh
# Add with detail (IDs in this section are examples; use the IDs list shows)
python3 "<skill_dir>/scripts/task-coach.py" add "Draft the invoice" \
  --notes "Use last month's numbers" --due 2031-04-05 --priority high

# Review
python3 "<skill_dir>/scripts/task-coach.py" list
python3 "<skill_dir>/scripts/task-coach.py" show 3
python3 "<skill_dir>/scripts/task-coach.py" search invoice

# Change something
python3 "<skill_dir>/scripts/task-coach.py" update 3 --priority normal \
  --due 2031-04-09
python3 "<skill_dir>/scripts/task-coach.py" update 3 --status cancelled

# Finish or postpone
python3 "<skill_dir>/scripts/task-coach.py" done 3
python3 "<skill_dir>/scripts/task-coach.py" snooze 3 2031-04-12T09:00:00+02:00

# Export tasks as JSON (not settings, coaching state or delivery records)
python3 "<skill_dir>/scripts/task-coach.py" export
```

- **Priority** is `low`, `normal`, or `high`.
- **Status** is `open`, `done`, or `cancelled`.
- **Due** accepts a date (`2031-04-05`) or a timestamp with an offset
  (`2031-04-05T12:00:00+02:00`).
- **Snooze** requires a timestamp with an offset and does not change the due date.
- `done` is idempotent and keeps history.

## Checklists in notes
Checklist items are ordinary Markdown task lines in notes, with or without a bullet;
nothing else is stored. `show ID` includes notes; `checklist show ID` returns progress.

```sh
python3 "<skill_dir>/scripts/task-coach.py" checklist show 3
python3 "<skill_dir>/scripts/task-coach.py" checklist check 3 2 \
  --expected-notes-digest NOTES_DIGEST
python3 "<skill_dir>/scripts/task-coach.py" checklist uncheck 3 2 \
  --expected-notes-digest NOTES_DIGEST
```

`checklist show` returns `checked`, `total`, items with a 1-based `index`, and
`notes_digest`; report progress as “6/11 checked” and pass that digest as
`--expected-notes-digest`. A different digest means the notes changed: re-read and
retry. Bare or `-`/`*`/`+`-bulleted `[ ]`, `[x]` or `[X]` lines with 0–3 leading spaces count.
Fenced blocks and all lines indented 4+ spaces are ignored, including nested items;
full nested-checklist support is not provided. A tick changes only the marker (plus
`updated_at`), never adds a bullet and never completes the task, even at the last item.

## Check-in days

Each task can restrict the days it is eligible for both initial check-ins and
follow-ups: `weekdays`, `weekends`, or `all` (the default).

```sh
python3 "<skill_dir>/scripts/task-coach.py" add "Garden" --check-in-days weekends
python3 "<skill_dir>/scripts/task-coach.py" update 4 --check-in-days weekdays
```

Task days narrow your global check-in days and hours; they never widen them.
`all` means every day your global window already allows. If a task's days never
overlap the global window, the task is still saved but cannot be scheduled.
`add`, a changed `update --check-in-days`, reopening a task with
`update --status open`, and a `setup --update --weekdays` change print a
non-blocking warning on stderr so you can stage a task before widening the
global window. `list` and `show` always report what was actually saved.

Overdue dates do not override day preferences. You can reply to and work on any
task on any day, inside or outside its check-in days and hours.

## Recurring tasks

Give a repeating task an explicit first due date and a positive interval of
days, weeks, or months:

```sh
python3 "<skill_dir>/scripts/task-coach.py" add "Replace filter" \
  --repeat "3 months" --due 2026-01-31

# read cycle_id from show, then complete with the real date
python3 "<skill_dir>/scripts/task-coach.py" show 5
python3 "<skill_dir>/scripts/task-coach.py" done 5 \
  --completed-at 2026-10-31 \
  --expected-cycle CYCLE_ID_FROM_SHOW \
  --completion-id UNIQUE_REQUEST_ID

# change or stop repeating
python3 "<skill_dir>/scripts/task-coach.py" update 5 --repeat "2 weeks"
python3 "<skill_dir>/scripts/task-coach.py" update 5 --remove-repeat
```

Only an explicit completion advances the task. Replies, snoozes, and cancellations
do not. The task stays overdue until you complete it, and no missed occurrences or
backlog are generated. The next due date is calculated from the actual completion
date, using calendar months, not fixed 90-day blocks. Month ends clamp sensibly:
January 31 plus three months is April 30; completing on October 31 moves the
next due date to January 31, 2027.

Intervals must be 1 to 9999 days, weeks, or months. A recurring task refuses a
plain `done ID`: it requires `--completed-at`, the current `--expected-cycle`, and
a unique `--completion-id`, which together prevent an accidental or duplicated
completion. Use the same values if you retry. Removing recurrence does not
complete or cancel the task.

## Task selection and due dates

Priority and due dates both raise a task's chance of being picked. Low, normal
and high priorities weigh 1, 2 and 4. A due date inside the next week raises the
weight up to 4.5 times as it approaches; an overdue task gets five times its base
weight. Due dates never override allowed days or hours or guarantee a reminder time.

Recurring tasks are excluded from check-ins until their due date arrives.
Ordinary dated tasks can be selected before their due date.

## Smart Snooze

Off by default. When enabled, an explicit “starting now” reply to a check-in
holds all Task Coach notifications until the end of your current window without
changing any task. It needs a confirmed route. Run
`runtime configure --confirm-setup` with that route first; a fresh or route-less
runtime refuses the write and creates no new store.

```sh
python3 "<skill_dir>/scripts/task-coach.py" runtime smart-snooze
python3 "<skill_dir>/scripts/task-coach.py" runtime smart-snooze --enable
python3 "<skill_dir>/scripts/task-coach.py" runtime smart-snooze --disable
```

## Delivery and Discord history

| Feature | Discord | Signal | Phone | ntfy |
|---|---|---|---|---|
| Native check-ins and replies | Yes | Yes | Yes | No |
| Optional history | Yes | No | No | No |
| Notification only | No | No | No | Yes |

Use one configured Hermes route per directory. Acceptance does not prove arrival.
Discord history defaults off and requires explicit on-demand consent.
For sparse alerts see [ntfy setup](../skills/task-coach/references/native-runtime.md#ntfy).

## Optional pip install

The skill install in the [README](../README.md#requirements-and-install) is the
supported path for Hermes. The helper is also
packaged for direct command-line use: `pip install .` from the repository installs
a `task-coach` entry point that accepts the same subcommands.

## Setup flags and defaults

`setup` accepts the flags below. `setup --update` is required to change an
existing configuration; `setup --update --interactive` shows saved values and
keeps them when you press Enter. Without `--update`, a different saved value is
refused rather than silently overwritten.

| Flag | Default | Notes |
| --- | --- | --- |
| `--timezone` | `UTC` | IANA name, e.g. `Europe/Paris` |
| `--weekdays` | `mon,tue,wed,thu,fri,sat,sun` | Comma-separated, distinct |
| `--notification-start` | `09:00` | Local time, `HH:MM` |
| `--notification-end` | `17:00` | Local time, same day |
| `--max-tasks-per-window` | `2` | 1–10 distinct tasks |
| `--max-unanswered-followups` | `1` | 0–20 per task |
| `--min-followup-interval` | `30` | Minutes, 1–1440 |
| `--max-followup-interval` | `120` | Minutes, 1–1440 |
| `--interactive` | off | Prompt for settings |
| `--update` | off | Explicitly update saved settings |

The maximum interval must be at least the minimum. The follow-up count multiplied
by the minimum interval must fit inside the same-day window; the maximum interval
need not fit. Overnight windows are not supported. Preferences alone never trigger a message.

## Data directory

With `HERMES_HOME` set, data lives in `$HERMES_HOME/task-coach`. Otherwise it uses
`$XDG_DATA_HOME/task-coach`, or `~/.local/share/task-coach` when that is unset.
Pass `--data-dir PATH` before the subcommand and use the same path every time.

```
task-coach/
├── config.json        saved preferences
├── tasks.sqlite3      tasks, schema version 2
├── coach.sqlite3      coaching episodes and engine state
└── outbox.sqlite3     send journal and delivery receipts
```

Only `init` and `setup` create the store; every other command refuses a missing
or uninitialized directory. Files must be owned by you with safe permissions:
`init` and `setup` apply directory mode `0700` and file mode `0600`, and other
commands refuse unsafe modes. Symlinked or hardlinked storage is refused.

Tasks use **schema version 2**; a fresh `init` creates it directly. There is no
migration from earlier releases and no upgrade command on this branch.

## Native cron and check-in wiring

When enabled, a native Hermes cron job runs a preflight wrapper every minute.
This is a check, not a message cadence. A quiet `wakeAgent: false` result wakes
nobody; a due result wakes an agent to compose and validate one check-in through
`hermes send`.

The daily plan selects up to your maximum number of distinct tasks, with one
opener and bounded unanswered follow-ups per task. Reply to a task and its
follow-ups stop; later tasks stay scheduled. Sequences do not overlap and keep at
least 30 minutes between opportunities, or your larger minimum follow-up
interval. Too few eligible tasks or too little window space produces fewer
check-ins, not repeats to fill a quota. Missed opportunities are not caught up.

The cron job is installed paused. Activation is a separate approval, and pausing
cron is separate from `coach pause`, which persists a global pause in the engine:

```sh
python3 "<skill_dir>/scripts/task-coach.py" coach pause
python3 "<skill_dir>/scripts/task-coach.py" coach resume
python3 "<skill_dir>/scripts/task-coach.py" coach status
```

`coach resume` clears the global pause but does not revive a stopped day or
unpause cron.

## Troubleshooting

- **"store is not initialized"** — run `init` or `setup` first, and check that
  `--data-dir` points at the same directory every time.
- **"configuration exists; use setup --update"** — settings are already saved.
  Add `--update` to change them deliberately.
- **"unsafe storage permissions"** — re-run `init` or `setup` to repair modes,
  and confirm you own the directory and files.
- **A task never gets check-ins** — its check-in days may not overlap the global
  window. Widen the window with `setup --update --weekdays`, or change the task
  with `update ID --check-in-days all`.
- **No messages arrive** — verify the native cron job exists and is not paused,
  that a check-in route was configured, and that global pause is off.
- **Fewer check-ins than the maximum** — the budget is a ceiling, not a quota;
  eligibility and window space usually explain the difference.
- **Check-ins in the TUI** — the TUI is a working surface, not a notification
  target. Reply in the configured chat to stop that chat's follow-ups.

Every refusal is deliberate. Do not edit or delete databases to work around a
safety check; fix the input or storage state instead.

## Reset

Only reset when you want a genuinely fresh start, not to bypass a refusal.

1. Stop every writer: conversations, manual commands, and background workers.
2. Pause the Task Coach cron job with the supported Hermes command and read it
   back to confirm. Leave unrelated jobs alone.
3. Inventory the data directory without following symlinks. Confirm which files
   are Task Coach's and whether you want a backup.
4. Remove only the approved files: `config.json`, `tasks.sqlite3`,
   `coach.sqlite3`, and `outbox.sqlite3`. Never use an unrestricted recursive
   delete over a directory you have not inspected.
5. Confirm the directory is empty or gone and that the installed skill is intact.
6. Run `init` and `setup` again when you are ready. Check-ins stay paused until
   you separately approve activation.
