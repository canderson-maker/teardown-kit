"""Start the watchdog. One instance only.

    python watchdog/run_watchdog.py

Set WATCHDOG_DISABLE=1 to idle it without hunting the process down.

Two lessons are baked into this file, both paid for in downtime:

1. A windowless launcher has NO stderr. If you register this as a
   scheduled task under pythonw.exe (Windows) or nohup with output
   discarded (POSIX), every log line written to the console goes into a
   black hole. When a supervisor dies at 00:27 and you find out 46 hours
   later, the reason it died is unrecoverable, because the only process
   that knew had nowhere to say it. So the file log below is attached
   before anything else can fail.

2. The single-instance guard has to be a live resource, not a lock file.
   A pid file left behind by a crash silences the next watchdog forever.
   A bound socket disappears the instant the process does. The keepalive
   task (see task-registration.md) relaunches this every 15 minutes, so
   "a copy is already running" is the COMMON path here, not a rare one.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from watchdog import HEARTBEAT_PATH, Watchdog, heartbeat_is_live  # noqa: E402

# Held for the lifetime of the process. Pick anything your app does not use.
INSTANCE_PORT = 5601
LOG_PATH = Path(__file__).resolve().parent.parent / "data" / "watchdog.log"


def _attach_file_log() -> None:
    """Rotating file log. Never fatal: a watchdog that cannot log must still watch."""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            LOG_PATH, maxBytes=1024 * 1024, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
        logging.getLogger().addHandler(handler)
    except OSError:
        logging.getLogger(__name__).warning("could not attach the file log", exc_info=True)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    _attach_file_log()
    log = logging.getLogger(__name__)
    log.info("watchdog starting (pid %s)", os.getpid())

    guard = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    held = False
    try:
        guard.bind(("127.0.0.1", INSTANCE_PORT))
        guard.listen(1)
        held = True
    except OSError:
        # The port is taken. By a real watchdog (fresh heartbeat), so yield.
        # By some unrelated program, so run anyway: a duplicate watchdog is
        # harmless (both are equally restrained, and each reads the other's
        # restarts as a new listener and stands down), but a watchdog
        # silently suppressed by a port collision is not.
        if heartbeat_is_live(HEARTBEAT_PATH):
            log.info("another watchdog is already on duty; leaving it to it")
            return 0
        log.warning(
            "guard port %s is held by another program and no live heartbeat "
            "exists; running without the single-instance guard",
            INSTANCE_PORT,
        )
    try:
        Watchdog().run()
    finally:
        if held:
            guard.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
