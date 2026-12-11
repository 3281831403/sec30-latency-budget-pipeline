"""Frame budgets over one tick window.

Targets:
  accuracy      overlap against an independent reading, pack order exact
  latency       slice units, warm re-asks nearly free, tenfold scale
  payload       serialized bytes, round trip, stability
  intake        units for the base batch, no work for refused lines
  consistency   store, tables and the reading agree at every capacity
  robustness    broken lines and malformed questions refused, no trace
  determinism   two runs over one batch render identical bytes and text
  observability the summary carries every documented column
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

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

CAPACITIES = (0, 2, 4, 6)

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


from framebudget import pipeline  # noqa: E402


def test_batch_reports_clean_and_broken_lines():
    lines = make_lines(11, 46) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 46
    assert report["rejected"] == BAD
    assert sum(report["reject_reasons"].values()) == BAD
    assert report["frames"] == len({row["frame"] for row in parse_reference(
        make_lines(11, 46))})


def test_hit_shape_and_pack_order():
    lines = make_lines(12, 120)
    records = parse_reference(lines)
    state = pipeline.build(lines)
    frame = records[0]["frame"]
    spec = spec_at(frame, BUDGETS[3], 4)
    answer = pipeline.search(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    want = pack(records, spec)
    assert isinstance(hits, list)
    assert len(hits) == len(want)
    for row in hits:
        assert set(row) == set(FIELDS)
        assert row["frame"] == frame
        assert isinstance(row["id"], int) and not isinstance(row["id"], bool)
    assert ids(hits) == ids(want)
    assert sum(row["cost"] for row in hits) <= BUDGETS[3]


def test_budget_drops_what_does_not_fit():
    lines = make_lines(13, 160)
    records = parse_reference(lines)
    state = pipeline.build(lines)
    frame = records[0]["frame"]
    for budget in BUDGETS:
        spec = spec_at(frame, budget, 10)
        want = pack(records, spec)
        assert ids(pipeline.search(state, spec)["hits"]) == ids(want), budget
        assert sum(row["cost"] for row in want) <= budget


def test_broken_lines_stay_out_of_the_payload():
    good = make_lines(14, 24)
    lines = good[:12] + bad_lines() + good[12:]
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 24
    assert report["rejected"] == BAD
    assert report["frames"] == len({row["frame"] for row in parse_reference(good)})


def test_summary_column_set():
    lines = make_lines(15, 40)
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "7"
    assert report["accepted"] == 40
    assert isinstance(report["top_phases"], list)
    assert len(report["top_phases"]) <= 3
    rendered = pipeline.text(state)
    assert json.loads(rendered)["accepted"] == 40
