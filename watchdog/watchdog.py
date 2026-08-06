"""A restrained supervisor for one long-running local app (stdlib only).

The whole point of this file is what it REFUSES to do. A watchdog that
restarts eagerly is worse than no watchdog: it kills busy-but-healthy
processes and it fights the owner's own hand on the keyboard. So every
effect here (probing, restarting, the clock, the heartbeat) is injected,
which means the safety behaviour can be proven offline. See
test_watchdog.py.

The restraint rules, and why each one exists:

* Debounce. One failed probe means nothing. Only FAILURES_TO_ACT
  consecutive failures act.
* A silent listener needs more proof than a refused port. "Refused" is
  unambiguous. "Accepted the connection then never answered" is also what
  a healthy app looks like when its worker threads are momentarily all
  busy, so HUNG_FAILURES_TO_ACT is deliberately double.
* Boot grace, with eyes. After any restart, probes are forgiven for
  BOOT_GRACE_S. An owner restart is DETECTED rather than assumed: on each
  failing tick the watchdog asks who is bound to the port, and a pid it
  has never seen means a human is bringing a server up right now. It arms
  the same grace and stands down.
* It only ever kills its own kind. Before killing the process bound to
  the port, the process image is checked against PROCESS_IMAGE_GUARD. A
  foreign program squatting the port is never touched, because killing it
  is not this tool's business and a relaunch could not bind anyway.
* Exponential backoff, then a hard hourly cap. Past MAX_RESTARTS_PER_HOUR
  the watchdog STOPS restarting and keeps honestly heartbeating "capped".
  It can never flap forever.
* A kill switch. WATCHDOG_DISABLE=1 idles the loop so you never have to
  hunt the process mid-debug.

Nothing in your app should start this. You start it, or you register it
as a scheduled task (see task-registration.md).
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

# --------------------------------------------------------------------- #
# CONFIG. This block is the only part you should need to edit.
# --------------------------------------------------------------------- #

APP_PORT = 5000
HEALTH_URL = f"http://127.0.0.1:{APP_PORT}/health"

# Relaunched verbatim when the app is judged dead. Keep it to the exact
# command you would type yourself; a launcher script that forks and exits
# would leave the watchdog supervising a process that is already gone.
APP_ROOT = Path(__file__).resolve().parent.parent  # <your-repo>
APP_COMMAND = [sys.executable, "-m", "your_app"]

# The image-name guard. The watchdog will only ever kill a process whose
# executable name contains this string. Set it to whatever your app runs
# as; leave it narrow. An empty string disables killing entirely, which
# is the safe way to try this kit out on a machine you care about.
PROCESS_IMAGE_GUARD = "python"

HEARTBEAT_PATH = APP_ROOT / "data" / "watchdog.json"
DISABLE_ENV = "WATCHDOG_DISABLE"

# Cadence and restraint. The tests pin this behaviour, so changing a
# number here should mean changing a test on purpose.
POLL_INTERVAL_S = 30.0
PROBE_TIMEOUT_S = 10.0
FAILURES_TO_ACT = 3          # consecutive "down" verdicts, about 90s
HUNG_FAILURES_TO_ACT = 6     # consecutive "hung" verdicts, about 3 min
BOOT_GRACE_S = 120.0
BACKOFF_BASE_S = 60.0
BACKOFF_MAX_S = 900.0
MAX_RESTARTS_PER_HOUR = 5
HEARTBEAT_STALE_S = 90.0     # older than this and the heartbeat is dead

# --------------------------------------------------------------------- #

_log = logging.getLogger("watchdog")

PROBE_OK = "ok"
PROBE_DOWN = "down"    # connection refused, nothing is listening
PROBE_HUNG = "hung"    # something is listening but it never answers

_IS_WINDOWS = os.name == "nt"


def probe(url: str = HEALTH_URL, timeout: float = PROBE_TIMEOUT_S) -> str:
    """One liveness probe: ok / down / hung.

    Any HTTP response at all, including a 500, counts as ok. The question
    this answers is "is the process alive and serving", not "is the app
    healthy". Conflating the two is how a watchdog ends up restarting a
    server because a database was slow.
    """
    try:
        with urllib.request.urlopen(url, timeout=timeout):
            return PROBE_OK
    except urllib.error.HTTPError:
        return PROBE_OK
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        if isinstance(reason, ConnectionRefusedError):
            return PROBE_DOWN
        return PROBE_HUNG
    except OSError:
        return PROBE_HUNG


def pid_listening_on(port: int = APP_PORT) -> int | None:
    """The pid bound to :port in LISTEN state, or None if unknown.

    None always means "I could not tell", never "nobody is there", and
    every caller treats it as a reason to do less rather than more.
    """
    try:
        if _IS_WINDOWS:
            out = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"],
                capture_output=True, text=True, timeout=15, check=False,
            ).stdout
            # The needle is colon-anchored so :5000 can never match :50001.
            # Honest assumption: "LISTENING" is the English state word. On a
            # localized Windows this returns None and the watchdog simply
            # relaunches without killing, which the port bind then referees.
            needle = f":{port}"
            for line in out.splitlines():
                parts = line.split()
                if (
                    len(parts) >= 5
                    and parts[0] == "TCP"
                    and parts[1].endswith(needle)
                    and parts[3] == "LISTENING"
                ):
                    return int(parts[4])
            return None
        # POSIX branch. Written from the lsof docs, exercised only on
        # Windows in this repo. Verify it on your machine before trusting
        # the kill path, or leave PROCESS_IMAGE_GUARD empty until you have.
        out = subprocess.run(
            ["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"],
            capture_output=True, text=True, timeout=15, check=False,
        ).stdout.split()
        return int(out[0]) if out else None
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def pid_image_matches(pid: int, guard: str = PROCESS_IMAGE_GUARD) -> bool:
    """True iff pid's executable name contains `guard`. Unknown means False.

    Unknown must mean False. The cost of a wrong True is killing a
    stranger's process; the cost of a wrong False is a restart that does
    not happen and shows up in the heartbeat as "capped".
    """
    if not guard:
        return False
    try:
        if _IS_WINDOWS:
            out = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=15, check=False,
            ).stdout
        else:
            out = subprocess.run(
                ["ps", "-p", str(pid), "-o", "comm="],
                capture_output=True, text=True, timeout=15, check=False,
            ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return guard.lower() in out.lower()


def restart_app(port: int = APP_PORT) -> bool:
    """Kill a wedged listener (only ours, only on our port), then relaunch.

    Returns True if a launch was attempted. Never raises: a supervisor
    that can crash is not a supervisor.
    """
    try:
        pid = pid_listening_on(port)
        if pid is not None:
            if not pid_image_matches(pid):
                # A foreign program holds the port. Killing it is not ours
                # to do and a relaunch could not bind anyway, so stall
                # honestly instead of shooting a stranger.
                _log.warning(
                    "pid %s holds port %s and is not ours; refusing to kill it",
                    pid, port,
                )
                return False
            # Kill only the pid actually bound to our port. Never a
            # name-based hunt: "kill every python" is how a watchdog takes
            # out the editor you were working in.
            if _IS_WINDOWS:
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/F"],
                    capture_output=True, timeout=15, check=False,
                )
            else:
                os.kill(pid, 9)
            time.sleep(2.0)
        kwargs = {"creationflags": 0x08000000} if _IS_WINDOWS else {}  # NO_WINDOW
        subprocess.Popen(
            APP_COMMAND,
            cwd=str(APP_ROOT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **kwargs,
        )
        _log.warning("watchdog relaunched the app")
        return True
    except Exception:  # noqa: BLE001 - the watchdog itself must never die
        _log.exception("restart attempt failed")
        return False


def write_heartbeat(path: Path, *, state: str, restarts_last_hour: int) -> None:
    """Atomically write the heartbeat (temp file then replace). Never raises.

    Atomic because the reader is usually a status page polling on its own
    schedule, and half a JSON file reads as a crash that did not happen.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "ts": time.time(),
            "pid": os.getpid(),
            "state": state,
            "restarts_last_hour": restarts_last_hour,
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        _log.exception("could not write the heartbeat")


def heartbeat_is_live(path: Path = HEARTBEAT_PATH) -> bool:
    """True iff some watchdog wrote this heartbeat within the fresh window."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return (time.time() - float(data["ts"])) <= HEARTBEAT_STALE_S
    except (OSError, ValueError, TypeError, KeyError):
        return False


class Watchdog:
    """The supervision loop. Every effect is injected so it can be tested."""

    def __init__(
        self,
        *,
        prober: Callable[[], str] = probe,
        restarter: Callable[[], bool] = restart_app,
        clock: Callable[[], float] = time.monotonic,
        heartbeat: Callable[[str, int], None] | None = None,
        disabled: Callable[[], bool] | None = None,
        pid_reader: Callable[[], int | None] | None = None,
    ) -> None:
        self._prober = prober
        self._restarter = restarter
        self._clock = clock
        # The watchdog's eyes for owner restarts. Consulted only on failing
        # ticks, so the happy path never shells out.
        self._pid_reader = pid_reader or pid_listening_on
        self._last_pid: int | None = None
        self._heartbeat = heartbeat or (
            lambda state, restarts: write_heartbeat(
                HEARTBEAT_PATH, state=state, restarts_last_hour=restarts
            )
        )
        self._disabled = disabled or (
            lambda: os.environ.get(DISABLE_ENV, "").strip().lower()
            in ("1", "true", "yes", "on")
        )
        self._consecutive_failures = 0
        self._restart_times: list[float] = []
        self._grace_until = self._clock() + BOOT_GRACE_S  # forgive a fresh boot
        self._next_restart_allowed = 0.0

    def tick(self) -> str:
        """One supervision step. Returns the state written to the heartbeat.

        States: watching, failing, restarted, backoff, capped, disabled.
        """
        now = self._clock()
        self._restart_times = [t for t in self._restart_times if now - t < 3600.0]

        if self._disabled():
            state = "disabled"
            self._consecutive_failures = 0
        else:
            verdict = self._prober()
            if verdict == PROBE_OK:
                self._consecutive_failures = 0
                state = "watching"
            elif now < self._grace_until:
                state = "watching"
            elif self._new_listener_appeared():
                # Someone is deliberately bringing a server up. Stand down
                # and arm the same grace rather than race a human.
                self._grace_until = now + BOOT_GRACE_S
                self._consecutive_failures = 0
                state = "watching"
            else:
                self._consecutive_failures += 1
                threshold = (
                    HUNG_FAILURES_TO_ACT if verdict == PROBE_HUNG else FAILURES_TO_ACT
                )
                if self._consecutive_failures < threshold:
                    state = "failing"
                elif len(self._restart_times) >= MAX_RESTARTS_PER_HOUR:
                    state = "capped"
                elif now < self._next_restart_allowed:
                    state = "backoff"
                else:
                    attempted = self._restarter()
                    self._restart_times.append(now)
                    self._consecutive_failures = 0
                    # Forget the old pid so our own child reads as a "new
                    # listener" on its first failing tick and earns one more
                    # grace window. This only ever adds patience.
                    self._last_pid = None
                    self._grace_until = now + BOOT_GRACE_S
                    backoff = min(
                        BACKOFF_MAX_S,
                        BACKOFF_BASE_S * (2 ** max(0, len(self._restart_times) - 1)),
                    )
                    self._next_restart_allowed = now + BOOT_GRACE_S + backoff
                    state = "restarted" if attempted else "failing"

        self._heartbeat(state, len(self._restart_times))
        return state

    def _new_listener_appeared(self) -> bool:
        """True iff a pid we have not seen before is bound to the port."""
        try:
            pid = self._pid_reader()
        except Exception:  # noqa: BLE001 - failing eyes must not stop the loop
            return False
        if pid is None:
            return False
        if pid != self._last_pid:
            self._last_pid = pid
            return True
        return False

    def run(self, sleeper: Callable[[float], None] = time.sleep) -> None:
        """The forever loop. Ctrl+C exits cleanly, nothing else stops it."""
        _log.info("watchdog on duty (interval %ss)", POLL_INTERVAL_S)
        while True:
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - supervision survives anything
                _log.exception("tick failed; continuing")
            try:
                sleeper(POLL_INTERVAL_S)
            except KeyboardInterrupt:
                _log.info("watchdog stopped by the owner")
                return
