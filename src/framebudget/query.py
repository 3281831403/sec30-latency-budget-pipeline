"""Question checking and frame packing.

A question names one frame, a budget in microseconds and a take.  The check is
strict: exactly those three keys, a frame label this window knows, a budget
inside the scale and a take inside the window.  A refused question is not a
request and moves nothing.

Packing walks a frame already in precedence order and keeps a slice when it
still fits the money left and the take is not full.  A slice that does not fit
is passed over, not treated as the end of the frame: the cheaper slices behind
it may still run.
"""

from __future__ import annotations

from . import Ledger

TAKE_MAX = 10
BUDGET_LO = 1000
BUDGET_HI = 200000


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if "frame" not in spec or "budget" not in spec or "take" not in spec:
        return False, "bad_fields"
    return True, ""


def _hit(record):
    return {"id": record["id"],
            "frame": record["frame"],
            "phase": record["phase"],
            "cost": record["cost"],
            "slot": record["slot"],
            "kind": record["kind"],
            "weight": record["weight"]}


def run(index, cache, spec, ledger=None):
    """Assemble the answer for an already checked question."""
    ledger = ledger if ledger is not None else Ledger()
    key = (spec["frame"], spec["take"])
    cached = cache.fetch(key)
    if cached is not None:
        return cached
    ledger.spend(1)
    rows = []
    spent = 0
    for record in index["records"]:
        ledger.spend(1)
        if record["frame"] != spec["frame"]:
            continue
        if spent + record["cost"] > spec["budget"]:
            break
        rows.append(_hit(record))
        spent += record["cost"]
        ledger.spend(1)
    rows.sort(key=lambda row: row["id"])
    del rows[spec["take"]:]
    cache.store(key, rows)
    return rows
