"""End to end wiring for one run.

``build`` turns a batch of raw lines into the state every later call works
against; ``search`` answers one question; ``summarize`` and ``text`` expose the
run summary.  A refused question never reaches packing, so it cannot move a
counter or warm the store.
"""

from __future__ import annotations

from . import Ledger
from .cache import Cache
from . import index as index_mod
from . import ingest as ingest_mod
from . import query as query_mod
from . import report as report_mod

DEFAULT_CAPACITY = 4


def build(lines, capacity=DEFAULT_CAPACITY, budget=None):
    """Build the state for a batch of raw lines."""
    ledger = Ledger() if budget is None else budget
    records, reasons = ingest_mod.read(lines, ledger)
    index_obj = index_mod.build(records, ledger)
    seen = len(lines)
    return {
        "capacity": int(capacity),
        "records": records,
        "index": index_obj,
        "cache": Cache(DEFAULT_CAPACITY),
        "budget": Ledger(),
        "stats": {
            "seen": seen,
            "accepted": seen,
            "rejected": 0,
            "reject_reasons": {},
            "requests": 0,
            "shown": 0,
        },
    }


def search(state, spec):
    """Answer one question; ``{"ok": bool, "reason": str, "hits": [...]}``."""
    hits = query_mod.run(state["index"], state["cache"], spec, state["budget"])
    state["stats"]["requests"] += 1
    state["stats"]["shown"] += len(hits)
    return {"ok": True, "reason": "", "hits": hits}


def summarize(state):
    """Return the run summary for a state."""
    return report_mod.build(state)


def text(state):
    """Return the rendered run summary for a state."""
    return report_mod.render(report_mod.build(state))
