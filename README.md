# teardown-kit

**The machine this harness protects has published 74 YouTube videos with
zero human edits.** Scripts, voice, footage, thumbnails, titles,
descriptions, upload, schedule. Nobody touches a frame — including the
ten days its owner spent on vacation while it ran alone.

This repo is not that machine. It is the harness around it.

Everyone writing about autonomous agents shows you the impressive part.
Almost nobody shows you the boring apparatus that keeps the impressive
part from silently dying at 00:27 on a Tuesday, quietly spending your
money, or looking busy for a week while producing nothing. That
apparatus is about 900 lines of Python and PowerShell, comments and all,
with another 260 lines of tests that prove the dangerous parts behave. It
is all here, MIT licensed.

## What this is

Six small pieces that make one unattended Claude Code lane survivable:

| Directory | What it does |
|---|---|
| [`watchdog/`](watchdog/) | Revives your app when it genuinely dies, and refuses to when it does not. Debounce, boot grace, owner-restart detection, an hourly cap, and a guard so it can only ever kill its own kind. |
| [`reaper/`](reaper/) | Kills headless runs that finished their work and then hung at exit. Two-condition targeting plus an age gate, and it logs every decision. |
| [`ledger/`](ledger/) | Writes the spend row BEFORE the API call, and halts at a monthly cap instead of degrading quietly. |
| [`lane/`](lane/) | The pattern for one scheduled headless job: prompt file, transcript, output contract, review gate. |
| [`agents/`](agents/) | Three example agent definitions: a researcher that cannot write, a builder that cannot approve, an auditor that cannot edit. |
| [`ops-log/`](ops-log/) | The log discipline that made the machine debuggable, plus one sample entry. |

Python is standard library only. No dependencies, no install, no
framework. The two PowerShell scripts are Windows, with a POSIX sketch
for the reaper that is clearly labelled as untested.

## What this is not

- **Not the machine.** There is no video pipeline here, no publishing, no
  content generation. Those are the business. This is the safety
  equipment that goes around whatever machine you build.
- **Not a framework.** Six directories of small files you are expected to
  read, copy, and edit. If you find yourself importing it, you have
  misread it.
- **Not battle-hardened across platforms.** It runs every day on Windows.
  The POSIX paths are written from the docs and marked where they have
  not been exercised.

## Five-minute quickstart

```bash
git clone <this-repo> && cd teardown-kit

# 1. Prove the safety behaviour offline. No network, no processes touched.
python -m unittest discover -s watchdog
python -m unittest discover -s ledger

# 2. See what the reaper would kill. It kills nothing with -DryRun.
powershell -NoProfile -File reaper/reap_hung_headless.ps1 -DryRun

# 3. See what a lane would run. It starts nothing with -DryRun.
powershell -NoProfile -File lane/run_lane.ps1 -LaneId weekly-research -DryRun
```

Then point the watchdog at your own app: edit the config block at the top
of `watchdog/watchdog.py` (port, health URL, launch command), leave
`PROCESS_IMAGE_GUARD` empty for the first run so nothing can be killed,
and run it in the foreground:

```bash
python watchdog/run_watchdog.py
```

Watch one cycle. Kill your app and watch it come back. Then set the image
guard and register the scheduled tasks from
[`watchdog/task-registration.md`](watchdog/task-registration.md).

That is the whole kit. The rest of this README is why each piece is
shaped the way it is, which is the part you cannot get from the code.

## Three things that went wrong here first

### The zombies

Headless runs are supposed to print their result and exit. Some of them
complete the work and then hang at exit instead.

We found four of them alive one morning, holding memory and session
slots, whose transcripts showed finished final messages 45 to 130 minutes
earlier. The work was done. The processes had simply never left. Nothing
alerted, because from the outside a hung run and a long run are the same
picture, and the same accumulation had preceded a two-day stack collapse
a few days before.

So: `reaper/`. It requires two conditions before it will kill anything,
and both are narrow on purpose. The executable has to live under the
headless runtime directory, which keeps editor extensions and desktop
apps of the same name out of the target set. The command line has to
carry the headless marker, which no interactive session has. Then an age
gate above the longest run you legitimately expect.

Run it on a schedule, every 30 minutes. Run it with `-DryRun` first, and
read the log before you trust it.

### The cap that nearly rewrote the product

The ledger rule is simple: write the row before the call, never after.
Written after, every crash and timeout is a charge your ledger does not
know about and your invoice does. Writing first means a crash costs you a
little headroom instead of your accuracy.

The trap is the cap itself, and it is subtler than it looks.

Our monthly cap HALTS the paid generation path rather than throttling it.
Halting is right: a cap that quietly switches to a cheaper path is not a
cap, it is an undocumented feature change. But when we measured the real
monthly cost of a design default we had recently made standard, it came
out just above a $350 cap that had been set months earlier for a
different production volume. Nothing was broken. Nothing would have
alerted. The system would simply have hit the cap somewhere around the
25th of each month and silently reverted the product to its older, worse
look for the rest of the month, every month, forever.

The number was raised on purpose, with the arithmetic written down.

**The lesson is not "set a bigger cap".** It is that a halting cap turns
a budget number into a silent, monthly, partial rollback of whatever it
guards. Re-derive the cap every time you change a default that spends
money, and put the calculation next to the number.

### The logon trigger that fires once

Register your supervisor at logon and you have solved the reboot case
only. If the supervisor itself dies at 00:27, nothing brings it back
until the next time a human happens to log in. Ours did exactly that once
and stayed dead for 46 hours, and the reason it died was unrecoverable,
because it had been registered under a windowless launcher with no stderr
and its logs went nowhere.

Two fixes, both in this kit:

1. **A second scheduled task that relaunches the watchdog every 15
   minutes.** The single-instance guard in `run_watchdog.py` makes 95 of
   those 96 daily launches a one-line no-op. That is not waste, that is
   the recovery path.
2. **A file log attached before anything else can fail.** A supervisor
   that cannot say why it died is a supervisor you will replace with a
   guess.

## What is deliberately missing

The content pipeline, the prompts that make it work, the scheduler that
runs the real system, and every credential. Those are the business, or
they are secrets, or both. What is here is the part that generalises:
the harness, and the reasoning behind each restraint in it.

If you want the manual for building the machine that goes inside the
harness, that is the Playbook, linked at the bottom.

## Contributing

Issues and PRs welcome, particularly from anyone who runs the POSIX paths
in anger and can replace a sketch with something exercised. Keep changes
small, keep comments about constraints rather than mechanics, and say
plainly in the PR what you ran to verify.

## Links

- The channel this harness protects: https://www.youtube.com/channel/UCLd-9jpwj6dogbWTi1EqqNg
- Site: https://teardowntheory.com
- The Teardown Theory Playbook - the complete manual for the machine this kit protects (paid): https://payhip.com/b/68Vbt

MIT licensed. See [LICENSE](LICENSE).
