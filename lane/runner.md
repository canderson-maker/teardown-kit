# The lane pattern

A **lane** is one recurring headless agent job. One prompt file, one
schedule entry, one declared output, one review gate. That is the whole
idea, and the discipline is in refusing to add a fifth thing.

This directory is a pattern, not a framework. Four small files:

| File | What it is |
|---|---|
| `schedule.example.json` | the shape of a lane definition |
| `prompts/research-brief.example.md` | a lane prompt, written to a contract |
| `run_lane.ps1` | about 80 lines that run one lane and judge the result |
| `runner.md` | this file |

Copy them, rename them, delete what you do not use.

## The four-part contract

**1. The prompt is a file, not a string in code.** It gets reviewed, it
gets diffed, and when the output changes character you can see exactly
which edit did it. A prompt buried in a scheduler config is a prompt
nobody reads again.

**2. The transcript goes somewhere permanent, one file per run.**

```
data/lanes/<lane-id>/<UTC timestamp>-<pid>.jsonl
```

Raw `stream-json`, newline-delimited, never overwritten. This is the
single highest-value habit in the kit. When a run produces something
strange, the transcript is the only place the answer lives, and the
morning you need it is always the morning after you would have deleted
it. Prune on age, never on "it looked fine".

**3. The output contract is a file the lane must write.** The lane
declares its output path in the schedule entry. The runner checks that
the file exists and is non-empty AFTER the process exits.

**A zero exit code is not success.** Headless runs exit 0 having written
nothing, having hit a permission prompt, having decided the task was
already done. The file on disk is the deliverable, so the file on disk is
the test. Three outcomes, and the log has to distinguish them:

- process failed (non-zero exit, timeout, crash)
- process succeeded, no output (the interesting failure, and the common one)
- process succeeded, output present (the only success)

**4. The review gate is outside the lane.** The lane writes its output
with status `needs-review`. Something else, a human or a separate auditor
agent, moves it to `approved`. The lane cannot approve itself, and the
approval flag lives in a different file from the output so it cannot be
written by the same generous edit permission.

Skipping this gate is how an autonomous system ships its first
embarrassing thing. The gate is cheap, it costs one glance per run.

## Running one

```
powershell -NoProfile -File lane/run_lane.ps1 -LaneId weekly-research -DryRun
powershell -NoProfile -File lane/run_lane.ps1 -LaneId weekly-research
```

Dry run first. It prints the exact command, the prompt path, and where
the transcript will land, without starting anything.

## Scheduling one

Windows, every Monday at 06:00, ordinary user rights:

```
schtasks /Create ^
  /TN "Lane weekly-research" ^
  /TR "powershell -NoProfile -File \"<your-repo>\lane\run_lane.ps1\" -LaneId weekly-research" ^
  /SC WEEKLY /D MON /ST 06:00 ^
  /RL LIMITED /F
```

POSIX, the same thing in cron:

```
0 6 * * 1 /usr/bin/env bash -lc 'cd <your-repo> && pwsh lane/run_lane.ps1 -LaneId weekly-research'
# (the runner is PowerShell; pwsh runs it on Linux/macOS, untested there - see the reaper's sketch note)
```

Then schedule the reaper too, every 30 minutes. Scheduled headless runs
are exactly the runs that hang at exit, and a lane you never watch is a
lane that quietly stops producing while its processes pile up. See
`../reaper/`.

## Sizing the timeout

Set `timeout_minutes` to roughly double the longest honest run you have
measured, and set the reaper's `-MaxAgeMinutes` above that. If those two
numbers are the wrong way around, the reaper kills healthy work and you
will spend a morning blaming the model.

## Start disabled

Every lane in `schedule.example.json` ships with `"enabled": false`. Run
it by hand until you have seen three good outputs in a row. A lane you
have never watched run should not be on a timer.
