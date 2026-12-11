"""Print the current value of every counted target next to its threshold.

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold,
verdict.  The last line repeats the readings in machine readable form.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from framebudget import Ledger, index, pipeline  # noqa: E402

NAME = "sec30-latency-budget-pipeline"
CORPUS = 380
BAD = 24
QUERIES = 30
CAPACITY = 8

LARGE_CORPUS = 3800
LARGE_BAD = 240
LARGE_QUERIES = 300

ACC_MIN = 0.95
SLICE_MAX = 262
SLICE_ONE_MAX = 112
WARM_RATIO_MAX = 0.05
BYTES_MAX = 16902
TRIAGE_MAX = 2268
LARGE_SLICE_MAX = 16505
LARGE_MEM_MAX = 2122935
ACCEPTED = 356
LARGE_ACCEPTED = 3560


PHASES = ('input', 'physics', 'render', 'net', 'audio')
KINDS = ('hard', 'fixed', 'soft')
KIND_WEIGHT = {'hard': 0, 'fixed': 1, 'soft': 2}
COST_LO = 100
COST_HI = 90000
SLOT_MAX = 7
FRAMES = tuple('F%05d' % n for n in range(0, 60))
COSTS = (100, 400, 900, 1600, 2500, 4000, 6000, 9000, 13000, 18000, 24000, 32000,
         45000, 60000, 80000, 90000)
SLOTS = (0, 1, 2, 3, 4, 5, 6, 7)
BUDGETS = (6000, 20000, 45000, 90000)
TAKE_MAX = 10

BAD_LINES = [
    'no-commas-here',
    'F00123,render,4000,2',
    'F00123,render,4000,2,hard,extra',
    'F0123,render,4000,2,hard',
    'F001234,render,4000,2,hard',
    'X00123,render,4000,2,hard',
    'F-0123,render,4000,2,hard',
    ',render,4000,2,hard',
    'F00123,Render,4000,2,hard',
    'F00123,gpu,4000,2,hard',
    'F00123,render,99,2,hard',
    'F00123,render,95000,2,hard',
    'F00123,render,4x00,2,hard',
    'F00123,render,,2,hard',
    'F00123,render,4000,-1,hard',
    'F00123,render,4000,8,hard',
    'F00123,render,4000,x,hard',
    'F00123,render,4000,2,',
    'F00123,render,4000,2,Hard',
    'F00123,render,4000,2,fast',
    'F00123,render,4000,2,hard;',
    'F00123,render,4000.5,2,hard',
    'F00123,render,000,2,hard',
    'F00123,render,90001,2,hard',
]

MALFORMED = BAD_LINES * 2

_FRAME = re.compile(r"^F[0-9]{5}$")

FIELDS = ('id', 'frame', 'phase', 'cost', 'slot', 'kind', 'weight')

EXPECTED_FIELDS = {
    "accepted",
    "rejected",
    "reject_reasons",
    "frames",
    "phases",
    "asks",
    "shown",
    "cache_hits",
    "cache_misses",
    "top_phases",
    "version",
}

CODES = ('bad_fields', 'bad_frame', 'bad_phase', 'bad_cost', 'bad_slot', 'bad_kind')


def make_lines(seed, n):
    """Deterministic batch of well formed frame slice reports."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        kind = rng.choices(KINDS, weights=(3, 4, 3))[0]
        out.append(",".join((rng.choice(FRAMES), rng.choice(PHASES),
                             str(rng.choice(COSTS)), str(rng.choice(SLOTS)), kind)))
    return out


def bad_lines():
    """Broken lines spread over the six refusal codes."""
    return list(BAD_LINES)


def batch_with_rejects(seed, total, broken):
    """A batch of ``total`` lines that carries ``broken`` broken ones."""
    good = make_lines(seed, total - broken)
    half = len(good) // 2
    noisy = bad_lines() * (broken // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def kind_variant(seed, n):
    """The batch with every phase spelled the other way."""
    out = []
    for line in make_lines(seed, n):
        parts = line.split(",")
        parts[1] = parts[1].upper()
        out.append(",".join(parts))
    return out


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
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
        records.append({
            "id": len(records),
            "frame": frame,
            "phase": phase,
            "cost": cost,
            "slot": slot,
            "kind": kind,
            "weight": KIND_WEIGHT[kind],
        })
    return records


def order_key(row):
    return (row['weight'], -row['cost'], row['slot'], row['id'])


def pack(records, spec):
    """Greedy pack of one frame against one budget."""
    order = [row for row in records if row["frame"] == spec["frame"]]
    order.sort(key=order_key)
    kept = []
    spent = 0
    for row in order:
        if spent + row["cost"] > spec["budget"]:
            continue
        kept.append({name: row[name] for name in FIELDS})
        spent += row["cost"]
        if len(kept) >= spec["take"]:
            break
    return kept


def reference_hits(records, spec):
    return pack(records, spec)


def spec_at(frame, budget, take):
    return {"frame": frame, "budget": budget, "take": take}


def make_specs(seed, n, take=4):
    rng = random.Random(seed)
    return [spec_at(rng.choice(FRAMES), rng.choice(BUDGETS), take) for _ in range(n)]


def f1(got, want):
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["id"] for hit in hits]


BAD_SPECS = [
    "not a question",
    None,
    17,
    {},
    {"frame": FRAMES[0], "budget": BUDGETS[1]},
    {"frame": FRAMES[0], "budget": BUDGETS[1], "take": 4, "extra": 1},
    {"frame": "", "budget": BUDGETS[1], "take": 4},
    {"frame": "F0123", "budget": BUDGETS[1], "take": 4},
    {"frame": "F0012x", "budget": BUDGETS[1], "take": 4},
    {"frame": "f00123", "budget": BUDGETS[1], "take": 4},
    {"frame": FRAMES[0], "budget": 999, "take": 4},
    {"frame": FRAMES[0], "budget": 200001, "take": 4},
    {"frame": FRAMES[0], "budget": True, "take": 4},
    {"frame": FRAMES[0], "budget": BUDGETS[1], "take": True},
    {"frame": FRAMES[0], "budget": BUDGETS[1], "take": 0},
    {"frame": FRAMES[0], "budget": BUDGETS[1], "take": TAKE_MAX + 1},
]


def block_intake():
    lines = batch_with_rejects(21, CORPUS, BAD)
    ledger = Ledger()
    state = pipeline.build(lines, capacity=CAPACITY, budget=ledger)
    report = pipeline.summarize(state)
    return [
        ("intake units", ledger.units, "<=", TRIAGE_MAX),
        ("accepted lines", report.get("accepted", -1), "==", ACCEPTED),
        ("payload bytes", len(index.serialize(state["index"])), "<=", BYTES_MAX),
    ]


def block_queries():
    lines = batch_with_rejects(21, CORPUS, BAD)
    records = parse_reference(lines)
    asked = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(31, QUERIES):
        scores.append(f1(pipeline.search(asked, spec)["hits"],
                         reference_hits(records, spec)))
    return [
        ("mean overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN),
        ("question units", asked["budget"].units, "<=", SLICE_MAX),
    ]


def block_tight():
    lines = batch_with_rejects(32, CORPUS, BAD)
    tight = pipeline.build(lines, capacity=CAPACITY)
    for spec in make_specs(33, QUERIES, take=1):
        pipeline.search(tight, spec)
    return [("take1 units", tight["budget"].units, "<=", SLICE_ONE_MAX)]


def block_warm():
    lines = batch_with_rejects(45, CORPUS, BAD)
    records = parse_reference(lines)
    warm = pipeline.build(lines, capacity=CAPACITY)
    specs = [spec_at(FRAMES[i], BUDGETS[i % 4], 4) for i in range(8)]
    before = warm["budget"].units
    first = [pipeline.search(warm, spec)["hits"] for spec in specs]
    first_cost = warm["budget"].units - before
    before = warm["budget"].units
    second = [pipeline.search(warm, spec)["hits"] for spec in specs]
    second_cost = warm["budget"].units - before
    wrong = sum(1 for spec, hits in zip(specs, second)
                if ids(hits) != ids(pack(records, spec)))
    return [
        ("warm ratio",
         round(0.0 if not first_cost else second_cost / first_cost, 3),
         "<=", WARM_RATIO_MAX),
        ("warm mismatch", wrong + (0 if first == second else 1), "==", 0),
    ]


def block_large():
    lines = batch_with_rejects(71, LARGE_CORPUS, LARGE_BAD)
    records = parse_reference(lines)
    large = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(201, LARGE_QUERIES):
        scores.append(f1(pipeline.search(large, spec)["hits"],
                         reference_hits(records, spec)))
    return [
        ("tenfold overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN),
        ("tenfold units", large["budget"].units, "<=", LARGE_SLICE_MAX),
        ("tenfold lines", len(large["index"]["records"]), "==", LARGE_ACCEPTED),
    ]


def block_memory():
    lines = batch_with_rejects(72, LARGE_CORPUS, LARGE_BAD)
    gc.collect()
    tracemalloc.start()
    state = pipeline.build(lines, capacity=CAPACITY)
    for spec in make_specs(202, 100):
        pipeline.search(state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return [("tenfold peak", peak, "<=", LARGE_MEM_MAX)]


def block_faulty():
    faulty = pipeline.build(bad_lines())
    report = pipeline.summarize(faulty)
    return [("faulty refused", report.get("rejected", -1), "==", BAD)]


def block_invalid():
    probe = pipeline.build(make_lines(22, 80), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS[:12]:
        try:
            if pipeline.search(probe, spec).get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    return [("invalid accepted", leaked, "==", 0)]


def block_determinism():
    one = pipeline.build(make_lines(23, CORPUS), capacity=CAPACITY)
    two = pipeline.build(make_lines(23, CORPUS), capacity=CAPACITY)
    return [
        ("same payload",
         1 if index.serialize(one["index"]) == index.serialize(two["index"]) else 0,
         "==", 1),
        ("same summary", 1 if pipeline.text(one) == pipeline.text(two) else 0,
         "==", 1),
        ("summary keys", len(pipeline.summarize(one)), "==", 11),
    ]


BLOCKS = (block_intake, block_queries, block_tight, block_warm, block_faulty,
          block_invalid, block_determinism, block_large, block_memory)


def rows():
    out = []
    for block in BLOCKS:
        try:
            out.extend(block())
        except Exception as exc:
            out.append((block.__name__ + " failed", -1, "==", 0))
    return out


def main():
    print("%-22s %14s   %-12s %s" % ("target", "value", "threshold", "verdict"))
    failures = 0
    measured = rows()
    metrics = {}
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        print("%-22s %14s   %-12s %s" % (name, value, op + " " + str(limit),
                                         "PASS" if ok else "FAIL"))
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
