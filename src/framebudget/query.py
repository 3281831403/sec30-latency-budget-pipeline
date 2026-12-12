"""Question checking and frame packing.

A question names one frame, a budget in microseconds and a take.  The check is
strict: exactly those three keys, a frame label this window knows, a budget
inside the scale and a take inside the window.  A refused question is not a
request and moves nothing: no counter, no cache, no ledger.

Packing walks a frame already in precedence order and keeps a slice when it
still fits the money left and the take is not full.  A slice that does not fit
is passed over, not treated as the end of the frame: the cheaper slices behind
it may still run.  A warm question is served from the store for no ledger
charge, and every answer is a private copy.
"""

from __future__ import annotations

import re

from . import Ledger

TAKE_MAX = 10
BUDGET_LO = 1000
BUDGET_HI = 200000

_FRAME = re.compile(r"^F[0-9]{5}$")
_SPEC_KEYS = frozenset(("frame", "budget", "take"))
_FIELDS = ("id", "frame", "phase", "cost", "slot", "kind", "weight")


def check(spec, vocab=()):
    """Return ``(ok, reason)`` for a question; a refusal names one reason."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if set(spec) != _SPEC_KEYS:
        return False, "bad_fields"
    frame = spec["frame"]
    if not isinstance(frame, str) or not _FRAME.match(frame):
        return False, "bad_frame"
    if frame not in vocab:
        return False, "bad_frame"
    budget = spec["budget"]
    if not isinstance(budget, int) or isinstance(budget, bool):
        return False, "bad_budget"
    if not BUDGET_LO <= budget <= BUDGET_HI:
        return False, "bad_budget"
    take = spec["take"]
    if not isinstance(take, int) or isinstance(take, bool):
        return False, "bad_take"
    if not 1 <= take <= TAKE_MAX:
        return False, "bad_take"
    return True, ""


def _hit(record):
    return {name: record[name] for name in _FIELDS}


def run(index, cache, spec, ledger=None):
    """Assemble the answer for an already checked question."""
    ledger = ledger if ledger is not None else Ledger()
    key = (spec["frame"], spec["budget"], spec["take"])
    cached = cache.fetch(key)
    if cached is not None:
        return cached

    ledger.spend(1)
    records_by_id = index["records_by_id"]
    rows = []
    spent = 0
    budget = spec["budget"]
    take = spec["take"]
    for record_id in index["postings"][spec["frame"]]:
        ledger.spend(1)
        record = records_by_id[record_id]
        if spent + record["cost"] > budget:
            # Pass this slice over; cheaper slices behind it may still fit.
            continue
        rows.append(_hit(record))
        spent += record["cost"]
        if len(rows) >= take:
            break
    cache.store(key, rows)
    return [dict(row) for row in rows]
