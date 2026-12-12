"""Frame tables over accepted slices.

Every slice is filed under the frame it belongs to, and each frame is ordered by
precedence first, then by what it costs the frame, then by the worker and the
order it arrived.  That is the order a short frame walks when it decides which
slices still run.

The payload is one compact document: rows are positional arrays and the frame
table is the only map.  It carries no wall clock field, so the same batch renders
the same bytes on every run, and a round trip rebuilds an equivalent table.
"""

from __future__ import annotations

import json

from . import KIND_WEIGHT, Ledger

_MAGIC = "FB7"
_FIELDS = ("id", "frame", "phase", "cost", "slot", "kind", "weight")
# Frame and weight are derivable on a round trip: the frame from the postings
# map and the weight from the kind.  Keeping them out of every row is what
# holds a full window under the payload budget.
_STORED_FIELDS = ("id", "phase", "cost", "slot", "kind")


def bucket_of(record):
    """The frame one slice belongs to."""
    return record["frame"]


def order_key(record):
    """Order inside a frame: owed first, dearest first, then worker and arrival."""
    return (record["weight"], -record["cost"], record["slot"], record["id"])


def build(records, ledger=None):
    """File every slice under its frame and order each frame for packing."""
    ledger = ledger if ledger is not None else Ledger()
    buckets = {}
    for record in records:
        ledger.spend(1)
        frame = bucket_of(record)
        ledger.spend(1)
        buckets.setdefault(frame, []).append(record)
    postings = {}
    for frame, group in buckets.items():
        group.sort(key=order_key)
        postings[frame] = [row["id"] for row in group]
    ledger.spend(len(records))
    return {
        "records": list(records),
        "records_by_id": {record["id"]: record for record in records},
        "postings": postings,
        "vocab": sorted(postings),
    }


def serialize(index):
    """Write the frame tables out as deterministic compact bytes."""
    payload = {
        "m": _MAGIC,
        "f": list(_STORED_FIELDS),
        "r": [[row[name] for name in _STORED_FIELDS] for row in index["records"]],
        "p": {frame: list(ids) for frame, ids in index["postings"].items()},
    }
    return json.dumps(payload, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def deserialize(data):
    """Rebuild the frame tables from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown payload")
    names = payload["f"]
    slim = [dict(zip(names, row)) for row in payload["r"]]
    postings = {frame: list(ids) for frame, ids in payload["p"].items()}
    frame_of = {}
    for frame, ids in postings.items():
        for record_id in ids:
            frame_of[record_id] = frame
    records = []
    for row in slim:
        kind = row["kind"]
        records.append({
            "id": row["id"],
            "frame": frame_of[row["id"]],
            "phase": row["phase"],
            "cost": row["cost"],
            "slot": row["slot"],
            "kind": kind,
            "weight": KIND_WEIGHT[kind],
        })
    return {
        "records": records,
        "records_by_id": {row["id"]: row for row in records},
        "postings": postings,
        "vocab": sorted(postings),
    }
