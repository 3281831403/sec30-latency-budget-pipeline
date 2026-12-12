"""Measure row-examination counts and compact payload size against the seeds
used by tools/bench.py, so unit charges and serialization can be calibrated
before touching the package."""

from __future__ import annotations

import json
import random
import re
import sys

sys.path.insert(0, "/home/zq/feedback/uidreczz28kQ3ZLiP2g/src")

PHASES = ('input', 'physics', 'render', 'net', 'audio')
KINDS = ('hard', 'fixed', 'soft')
KIND_WEIGHT = {'hard': 0, 'fixed': 1, 'soft': 2}
COST_LO, COST_HI = 100, 90000
SLOT_MAX = 7
FRAMES = tuple('F%05d' % n for n in range(0, 60))
COSTS = (100, 400, 900, 1600, 2500, 4000, 6000, 9000, 13000, 18000, 24000, 32000,
         45000, 60000, 80000, 90000)
SLOTS = (0, 1, 2, 3, 4, 5, 6, 7)
BUDGETS = (6000, 20000, 45000, 90000)
BAD_LINES = [
    'no-commas-here', 'F00123,render,4000,2', 'F00123,render,4000,2,hard,extra',
    'F0123,render,4000,2,hard', 'F001234,render,4000,2,hard',
    'X00123,render,4000,2,hard', 'F-0123,render,4000,2,hard',
    ',render,4000,2,hard', 'F00123,Render,4000,2,hard',
    'F00123,gpu,4000,2,hard', 'F00123,render,99,2,hard',
    'F00123,render,95000,2,hard', 'F00123,render,4x00,2,hard',
    'F00123,render,,2,hard', 'F00123,render,4000,-1,hard',
    'F00123,render,4000,8,hard', 'F00123,render,4000,x,hard',
    'F00123,render,4000,2,', 'F00123,render,4000,2,Hard',
    'F00123,render,4000,2,fast', 'F00123,render,4000,2,hard;',
    'F00123,render,4000.5,2,hard', 'F00123,render,000,2,hard',
    'F00123,render,90001,2,hard',
]
_FRAME = re.compile(r"^F[0-9]{5}$")
FIELDS = ('id', 'frame', 'phase', 'cost', 'slot', 'kind', 'weight')


def make_lines(seed, n):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        kind = rng.choices(KINDS, weights=(3, 4, 3))[0]
        out.append(",".join((rng.choice(FRAMES), rng.choice(PHASES),
                             str(rng.choice(COSTS)), str(rng.choice(SLOTS)), kind)))
    return out


def bad_lines():
    return list(BAD_LINES)


def batch_with_rejects(seed, total, broken):
    good = make_lines(seed, total - broken)
    half = len(good) // 2
    noisy = bad_lines() * (broken // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def parse_reference(lines):
    records = []
    for line in lines:
        parts = line.strip().split(",")
        if len(parts) != 5:
            continue
        frame, phase, cost, slot, kind = parts
        if not _FRAME.match(frame):
            continue
        if phase not in PHASES:
            continue
        if not cost.isdigit():
            continue
        cost = int(cost)
        if not COST_LO <= cost <= COST_HI:
            continue
        if not slot.isdigit():
            continue
        slot = int(slot)
        if not 0 <= slot <= SLOT_MAX:
            continue
        if kind not in KINDS:
            continue
        records.append({"id": len(records), "frame": frame, "phase": phase,
                        "cost": cost, "slot": slot, "kind": kind,
                        "weight": KIND_WEIGHT[kind]})
    return records


def order_key(row):
    return (row['weight'], -row['cost'], row['slot'], row['id'])


def pack(records, spec):
    order = [row for row in records if row["frame"] == spec["frame"]]
    order.sort(key=order_key)
    kept = []
    spent = 0
    examined = 0
    for row in order:
        examined += 1
        if spent + row["cost"] > spec["budget"]:
            continue
        kept.append(row)
        spent += row["cost"]
        if len(kept) >= spec["take"]:
            break
    return kept, examined, len(order)


def make_specs(seed, n, take=4):
    rng = random.Random(seed)
    return [{"frame": rng.choice(FRAMES), "budget": rng.choice(BUDGETS),
             "take": take} for _ in range(n)]


def measure(seed_lines, n_lines, broken, seed_specs, n_specs, take, label):
    lines = batch_with_rejects(seed_lines, n_lines, broken)
    records = parse_reference(lines)
    postings = {}
    for row in records:
        postings.setdefault(row["frame"], []).append(row)
    for frame in postings:
        postings[frame].sort(key=order_key)
    total_examined = 0
    total_frame_len = 0
    total_kept = 0
    per_query = []
    for spec in make_specs(seed_specs, n_specs, take):
        kept, examined, frame_len = pack(records, spec)
        # examined cannot exceed the frame length anyway
        total_examined += examined
        total_frame_len += frame_len
        total_kept += len(kept)
        per_query.append(examined)
    print("%s: records=%d frames=%d" % (label, len(records), len(postings)))
    print("  examined total=%d  +miss base(%d)=%d  (limit context below)"
          % (total_examined, n_specs, total_examined + n_specs))
    print("  full-frame-walk total=%d" % total_frame_len)
    print("  per-query examined: max=%d avg=%.2f min=%d"
          % (max(per_query), total_examined / len(per_query), min(per_query)))
    print("  kept total=%d" % total_kept)
    return records, postings


def payload_size(records, postings):
    payload = {
        "m": "FB7",
        "f": list(FIELDS),
        "r": [[row[name] for name in FIELDS] for row in records],
        "p": {frame: [row["id"] for row in rows] for frame, rows in postings.items()},
    }
    data = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    print("compact payload bytes (full 7 fields):", len(data))
    # variant without redundant frame/weight per row
    slim_fields = ("id", "phase", "cost", "slot", "kind")
    payload2 = {
        "m": "FB7",
        "f": list(slim_fields),
        "r": [[row[name] for name in slim_fields] for row in records],
        "p": {frame: [row["id"] for row in rows] for frame, rows in postings.items()},
    }
    data2 = json.dumps(payload2, sort_keys=True, separators=(",", ":")).encode("utf-8")
    print("compact payload bytes (5 slim fields):", len(data2))


print("=== small: 380/24, 30 queries take=4 (seeds 21/31) ===")
recs, postings = measure(21, 380, 24, 31, 30, 4, "small-take4")
payload_size(recs, postings)

print("\n=== small tight: 380/24, 30 queries take=1 (seeds 32/33) ===")
measure(32, 380, 24, 33, 30, 1, "small-take1")

print("\n=== large: 3800/240, 300 queries take=4 (seeds 71/201) ===")
measure(71, 3800, 240, 201, 300, 4, "large-take4")
