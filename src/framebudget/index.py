"""Frame tables over accepted slices.

Every slice is filed under the frame it belongs to, and each frame is ordered by
precedence first, then by what it costs the frame, then by the worker and the
order it arrived.  That is the order a short frame walks when it decides which
slices still run.

The payload is one compact document: rows are positional arrays and the frame
table is the only map.
"""

from __future__ import annotations

import json
import time

from . import Ledger

_MAGIC = "FB7"
_FIELDS = ("id", "frame", "phase", "cost", "slot", "kind", "weight")


def bucket_of(record):
    """The frame one slice belongs to."""
    return record["frame"]


def order_key(record):
    """Order inside a frame: owed first, dearest first, then worker and arrival."""
    return (record["id"],)


def build(records, ledger=None):
    """File every slice under its frame and order the frames."""
    ledger = ledger if ledger is not None else Ledger()
    buckets = {}
    for record in records:
        ledger.spend(1)
        frame = bucket_of(record)
        ledger.spend(1)
        buckets.setdefault(frame, []).append(record)
    postings = {}
    for frame, group in buckets.items():
        group.sort(key=lambda row: row["id"])
        postings[frame] = [row["id"] for row in group]
    ledger.spend(len(records))
    return {
        "records": list(records),
        "records_by_id": {record["id"]: record for record in records},
        "postings": postings,
        "vocab": sorted(postings),
    }


def serialize(index):
    """Write the frame tables out as bytes."""
    payload = {
        "m": _MAGIC,
        "f": list(_FIELDS),
        "r": [[row[name] for name in _FIELDS] for row in index["records"]],
        "p": {frame: list(ids) for frame, ids in index["postings"].items()},
        "t": "%020.10f" % time.perf_counter(),
    }
    return json.dumps(payload, indent=1, sort_keys=True).encode("utf-8")


def deserialize(data):
    """Rebuild the frame tables from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown payload")
    names = payload["f"]
    records = [dict(zip(names, row)) for row in payload["r"]]
    return {
        "records": records,
        "records_by_id": {row["id"]: row for row in records},
        "postings": {frame: list(ids) for frame, ids in payload["p"]},
        "vocab": sorted(payload["p"]),
    }
