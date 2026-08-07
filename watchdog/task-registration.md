# Registering the watchdog so it survives you

The watchdog is inert until something starts it. Two triggers, not one.

Substitute your own paths for `<your-repo>`. On Windows `%USERPROFILE%`
is your home directory; on POSIX it is `$HOME`.

## Windows (Task Scheduler)

**Run these from cmd.exe, not PowerShell.** The `\"` escapes below are
cmd syntax. Pasted into PowerShell, they arrive at schtasks mangled, the
task registers anyway, and every run fails instantly with a nonzero
result code and an empty log — we lost 23 hours to exactly this the day
after writing this file. From PowerShell, use `Register-ScheduledTask`
with `New-ScheduledTaskAction` instead (no string-quoting layer at all).
Whichever way you register, run the task once and READ THE LOG before
you trust it; "Status: Ready" proves registration, not execution.

**1. Start it at logon.**

```
schtasks /Create ^
  /TN "App Watchdog" ^
  /TR "\"<your-repo>\.venv\Scripts\pythonw.exe\" \"<your-repo>\watchdog\run_watchdog.py\"" ^
  /SC ONLOGON ^
  /RL LIMITED ^
  /F
```

`/RL LIMITED` runs it with ordinary user rights. A supervisor that can
kill processes has no business holding admin. `/F` replaces the existing
copy, so re-running this can never stack duplicates.

`pythonw.exe` is the windowless launcher, which is why `run_watchdog.py`
attaches a file log before it does anything else. Under `pythonw` there
is no stderr, and a supervisor that dies silently is worse than no
supervisor at all.

**2. Keep it started.**

```
schtasks /Create ^
  /TN "App Watchdog Keepalive" ^
  /TR "\"<your-repo>\.venv\Scripts\pythonw.exe\" \"<your-repo>\watchdog\run_watchdog.py\"" ^
  /SC MINUTE /MO 15 ^
  /RL LIMITED ^
  /F
```

**This second task is the one people skip, and it is the one that
matters.** A logon trigger fires once. If the watchdog itself dies at
00:27, nothing brings it back until the next time a human logs in, and
you find out how long that was only when you go looking. The keepalive
launches a copy every 15 minutes; the single-instance guard in
`run_watchdog.py` means 95 of those 96 daily launches log one line and
exit. That is not waste, that is the recovery path.

Run it now without logging out:

```
schtasks /Run /TN "App Watchdog"
```

Check what is registered, and remove both cleanly:

```
schtasks /Query /TN "App Watchdog" /V /FO LIST
schtasks /Delete /TN "App Watchdog" /F
schtasks /Delete /TN "App Watchdog Keepalive" /F
```

## POSIX sketch (untested here)

The equivalent shape on macOS or Linux. Written from the docs, not
exercised in this repo, so read it before you trust it.

**systemd user unit** at `$HOME/.config/systemd/user/app-watchdog.service`:

```ini
[Unit]
Description=App watchdog

[Service]
ExecStart=/usr/bin/python3 %h/<your-repo>/watchdog/run_watchdog.py
Restart=always
RestartSec=60

[Install]
WantedBy=default.target
```

```
systemctl --user enable --now app-watchdog
```

`Restart=always` replaces the keepalive task: systemd is the thing that
keeps the keeper. On macOS, a launchd agent with `KeepAlive` set to true
does the same job.

## Before you register anything

Run it in the foreground once and watch a full cycle:

```
python watchdog/run_watchdog.py
```

Leave `PROCESS_IMAGE_GUARD = ""` in `watchdog.py` for that first run.
With an empty guard no process image can ever match, so the watchdog
will relaunch your app but will never kill anything. Set the guard once
you have seen it behave.
