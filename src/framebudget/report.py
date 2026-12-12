"""Run summary.

The counters an operator pastes into a ticket, the store counters and the three
busiest phases.  The summary has a fixed eleven key shape and carries no wall
clock reading, so two runs over one batch render byte for byte identical text.
"""

from __future__ import annotations

import json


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
        "reject_reasons": dict(stats["reject_reasons"]),
        "frames": len(index["vocab"]),
        "phases": len(counts),
        "asks": int(stats["requests"]),
        "shown": int(stats["shown"]),
        "cache_hits": int(cache["hits"]),
        "cache_misses": int(cache["misses"]),
        "top_phases": busiest,
        "version": "7",
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1, sort_keys=True)
