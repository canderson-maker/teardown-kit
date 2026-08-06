"""An append-only spend ledger with a cap that HALTS (stdlib only).

Two rules, and the whole file exists to enforce them.

RULE 1: the row is written BEFORE the spending call, never after.
    Written after, every crash, timeout and lost connection is a charge
    your ledger does not know about. Your provider's invoice knows about
    it. Writing first means a crash over-counts: you lose a little
    headroom under the cap. That is the cheap direction to be wrong in.
    Reconcile the true cost afterwards with settle().

RULE 2: the cap halts. It does not throttle, downgrade or queue.
    A cap that silently switches to a cheaper path is not a cap, it is an
    undocumented feature change that fires at the worst possible moment,
    which is the end of the month when your best work is queued. See the
    README section "The cap that nearly rewrote the product".

Storage is one JSON object per line. Append-only because an audit trail
you can rewrite is not an audit trail. A correction is a new row, never
an edit to an old one.

    from spend_ledger import SpendHalted, reserve, settle, spent_this_month

    try:
        entry = reserve(LEDGER, "hero-clip", estimate_usd=0.40, cap_usd=50.0)
    except SpendHalted as exc:
        log.error("refused: %s", exc)   # loud. never a silent fallback.
        raise
    result = call_the_paid_api()
    settle(LEDGER, entry, actual_usd=result.cost)
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path

# Guards this process only. Two processes sharing one ledger file can each
# pass the cap check before either writes, so the cap can be exceeded by
# one call per extra writer. If you run concurrent spenders, put the
# ledger behind one process or a real database.
_lock = threading.Lock()


class SpendHalted(RuntimeError):
    """The cap would be exceeded. Nothing was spent and nothing was written."""


def month_key(ts: float | None = None) -> str:
    """The ledger's month bucket, in local time.

    Local time is a deliberate choice: caps are a budget decision and
    budgets are argued about in the owner's calendar month, not UTC's. If
    your provider resets on its own clock, match theirs instead and write
    down which one you picked.
    """
    return time.strftime("%Y-%m", time.localtime(ts if ts is not None else time.time()))


def read_rows(path: Path) -> list[dict]:
    """Every readable row. A missing ledger is an empty one, not an error."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    rows: list[dict] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            # A torn final line from a killed process. Skipping it
            # under-counts by one row, which is why a torn line must never
            # be silently normal: log it if you have a logger here.
            continue
    return rows


def spent_this_month(path: Path, month: str | None = None) -> float:
    """Total recorded spend for the month, reservations plus corrections."""
    month = month or month_key()
    return round(sum(float(r.get("usd", 0.0)) for r in read_rows(path) if r.get("month") == month), 6)


def _append(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())  # the point of writing first is surviving a crash


def reserve(path: Path, label: str, *, estimate_usd: float, cap_usd: float) -> str:
    """Check the cap, write the row, return its id. Call this BEFORE spending.

    Raises SpendHalted if this spend would cross the cap. The caller must
    let that propagate or fail loudly; catching it and quietly doing
    something cheaper instead is the exact trap this module is built to
    stop.
    """
    estimate = max(0.0, float(estimate_usd))
    with _lock:
        month = month_key()
        already = spent_this_month(path, month)
        if already + estimate > cap_usd + 1e-9:
            raise SpendHalted(
                f"{label}: ${estimate:.2f} would take {month} to "
                f"${already + estimate:.2f} against a ${cap_usd:.2f} cap"
            )
        entry_id = uuid.uuid4().hex[:12]
        _append(path, {
            "id": entry_id,
            "ts": time.time(),
            "month": month,
            "label": label,
            "usd": estimate,
            "kind": "reserve",
        })
        return entry_id


def settle(path: Path, entry_id: str, *, actual_usd: float) -> float:
    """Record the difference between the estimate and the real charge.

    Appends a delta row rather than editing the reservation, so the
    ledger still shows what you believed at the time you believed it.
    Returns the delta (positive means the call cost more than estimated).
    """
    with _lock:
        rows = read_rows(path)
        reserved = next(
            (float(r.get("usd", 0.0)) for r in rows
             if r.get("id") == entry_id and r.get("kind") == "reserve"),
            None,
        )
        if reserved is None:
            raise KeyError(f"no reservation {entry_id} in this ledger")
        delta = round(max(0.0, float(actual_usd)) - reserved, 6)
        if delta:
            _append(path, {
                "id": entry_id,
                "ts": time.time(),
                # The delta belongs to the month of the SETTLEMENT, which
                # is almost always the reservation's month. When a call
                # spans midnight on the last of the month, the correction
                # lands in the month that will be invoiced for it.
                "month": month_key(),
                "label": "settle",
                "usd": delta,
                "kind": "settle",
            })
        return delta
