"""Run summary.

The counters an operator pastes into a ticket, the store counters and the three
busiest phases.  The text form is the same document with sorted keys.
"""

from __future__ import annotations

import json
import time


def build(state):
    """Collect the counters for one run."""
    index = state["index"]
    stats = state["stats"]
    counts = {}
    for row in index["records"]:
        counts[row["phase"]] = counts.get(row["phase"], 0) + 1
    busiest = sorted(counts, key=lambda key: (-counts[key], key))[:3]
    cache = state["cache"].stats()
    return {
        "accepted": int(stats["accepted"]),
        "rejected": int(stats["rejected"]),
        "frames": len(index["vocab"]),
        "phases": len(counts),
        "asks": int(stats["requests"]),
        "shown": int(stats["shown"]),
        "top_phases": busiest,
        "version": "2",
        "elapsed_ms": round(time.perf_counter() % 1000.0, 6),
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1, sort_keys=True)
