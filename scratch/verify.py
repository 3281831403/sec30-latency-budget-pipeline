"""Hidden-scenario sweep: every numeric and behavioural promise from the task
brief, checked against independent reference implementations copied from the
public test module.  Exits non-zero on the first broken promise.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc

sys.path.insert(0, "/home/zq/feedback/uidreczz28kQ3ZLiP2g/src")

from framebudget import pipeline, index as index_mod, Ledger, REJECT_CODES, KIND_WEIGHT

PHASES = ('input', 'physics', 'render', 'net', 'audio')
KINDS = ('hard', 'fixed', 'soft')
COST_LO, COST_HI = 100, 90000
SLOT_MAX = 7
FRAMES = tuple('F%05d' % n for n in range(0, 60))
COSTS = (100, 400, 900, 1600, 2500, 4000, 6000, 9000, 13000, 18000, 24000, 32000,
         45000, 60000, 80000, 90000)
SLOTS = (0, 1, 2, 3, 4, 5, 6, 7)
BUDGETS = (6000, 20000, 45000, 90000)
TAKE_MAX = 10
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
BAD_SPECS = [
    "not a question", None, 17, {},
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
EXPECTED_FIELDS = {"accepted", "rejected", "reject_reasons", "frames", "phases",
                   "asks", "shown", "cache_hits", "cache_misses", "top_phases",
                   "version"}

failures = []


def check(cond, label):
    if not cond:
        failures.append(label)
        print("FAIL:", label)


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
        if not _FRAME.match(frame) or phase not in PHASES:
            continue
        if not cost.isdigit():
            continue
        cost = int(cost)
        if not COST_LO <= cost <= COST_HI:
            continue
        if not slot.isdigit():
            continue
        slot = int(slot)
        if not 0 <= slot <= SLOT_MAX or kind not in KINDS:
            continue
        records.append({"id": len(records), "frame": frame, "phase": phase,
                        "cost": cost, "slot": slot, "kind": kind,
                        "weight": KIND_WEIGHT[kind]})
    return records


def order_key(row):
    return (row['weight'], -row['cost'], row['slot'], row['id'])


def pack(records, spec):
    order = sorted((r for r in records if r["frame"] == spec["frame"]),
                   key=order_key)
    kept, spent = [], 0
    for row in order:
        if spent + row["cost"] > spec["budget"]:
            continue
        kept.append({name: row[name] for name in FIELDS})
        spent += row["cost"]
        if len(kept) >= spec["take"]:
            break
    return kept


def make_specs(seed, n, take=4):
    rng = random.Random(seed)
    return [{"frame": rng.choice(FRAMES), "budget": rng.choice(BUDGETS),
             "take": take} for _ in range(n)]


def ids(hits):
    return [h["id"] for h in hits]


# ---------------------------------------------------------------- 1. ordering
print("== ordering / skip / exact match over many seeds ==")
for seed in range(50, 60):
    lines = make_lines(seed, 300)
    records = parse_reference(lines)
    state = pipeline.build(lines)
    for spec in make_specs(seed + 100, 25):
        got = pipeline.search(state, spec)["hits"]
        want = pack(records, spec)
        check(ids(got) == ids(want), f"seed{seed} exact ids {spec}")
        check([set(r) == set(FIELDS) for r in got] == [True] * len(got),
              "hit field set")
        # weights ascending inside answer; costs descending within a kind
        keys = [order_key(r) for r in got]
        check(keys == sorted(keys), "answer follows precedence order")
        check(sum(r["cost"] for r in got) <= spec["budget"], "budget respected")
        check(len(got) <= spec["take"], "take respected")

# every budget/take combination on one frame, including the skip-don't-stop path
lines = make_lines(77, 400)
records = parse_reference(lines)
state = pipeline.build(lines)
for frame in FRAMES[:15]:
    for budget in BUDGETS:
        for take in (1, 4, 8, 10):
            spec = {"frame": frame, "budget": budget, "take": take}
            check(ids(pipeline.search(state, spec)["hits"])
                  == ids(pack(records, spec)), f"grid {frame} {budget} {take}")

# ---------------------------------------------------------------- 2. determinism
print("== determinism ==")
lines = make_lines(23, 380)
one = pipeline.build(lines, capacity=8)
two = pipeline.build(lines, capacity=8)
b1 = index_mod.serialize(one["index"])
b2 = index_mod.serialize(two["index"])
check(b1 == b2, "two builds render identical bytes")
check(pipeline.text(one) == pipeline.text(two), "two builds render identical text")
check(index_mod.serialize(one["index"]) == b1, "re-serialize is stable")
# two stored copies of one batch are byte identical
three = pipeline.build(list(lines), capacity=8)
check(index_mod.serialize(three["index"]) == b1, "second stored copy identical")

# round trip: deserialize, then pack ten times, results match pre-roundtrip
restored = index_mod.deserialize(b1)
state_rt = pipeline.build(lines, capacity=8)
state_rt["index"] = restored
for i, spec in enumerate(make_specs(99, 10)):
    before = pipeline.search(pipeline.build(lines, capacity=8), spec)["hits"]
    after = pipeline.search(state_rt, spec)["hits"]
    check(ids(before) == ids(after), f"round trip pack {i}")
check(index_mod.serialize(restored) == b1, "re-serialize after round trip stable")

# ---------------------------------------------------------------- 3. cache
print("== cache semantics ==")
lines = batch_with_rejects(45, 380, 24)
records = parse_reference(lines)
for capacity in (0, 2, 4, 6):
    states = {}
    answers = {}
    for order_tag, specs in (
        ("forward", make_specs(31, 30)),
        ("shuffled", sorted(make_specs(31, 30), key=lambda s: -s["budget"])),
        ("repeat", make_specs(31, 30) * 2),
    ):
        st = pipeline.build(lines, capacity=capacity)
        got = [pipeline.search(st, spec)["hits"] for spec in specs]
        states[order_tag] = st
        answers[order_tag] = got
    base = [pack(records, s) for s in make_specs(31, 30)]
    check(ids(answers["forward"][0]) == ids(base[0]), "cache base answer")
    for spec in make_specs(31, 30):
        a = pipeline.search(states["forward"], spec)["hits"]
        b = pipeline.search(states["shuffled"], spec)["hits"]
        check(ids(a) == ids(b), f"capacity {capacity}: order independent")
        check(ids(a) == ids(pack(records, spec)), f"capacity {capacity}: correct")

# caller mutation cannot poison later answers
st = pipeline.build(lines, capacity=8)
spec = make_specs(31, 8)[0]
first = pipeline.search(st, spec)["hits"]
first.clear()
if first is not None:
    pass
again = pipeline.search(st, spec)["hits"]
check(len(again) == len(pack(records, spec)), "clear() does not poison cache")
m = pipeline.search(st, spec)["hits"]
m[0]["id"] = -999
m.append({"junk": True})
clean = pipeline.search(st, spec)["hits"]
check(all("junk" not in r for r in clean), "edit does not poison cache rows")
check(clean[0]["id"] != -999, "edited id not retained")

# take=1 answer is the first row of the take=8 answer
for frame in FRAMES[:20]:
    spec1 = {"frame": frame, "budget": 45000, "take": 1}
    spec8 = {"frame": frame, "budget": 45000, "take": 8}
    h1 = pipeline.search(st, spec1)["hits"]
    h8 = pipeline.search(st, spec8)["hits"]
    if h1:
        check(h8 and ids(h1) == [ids(h8)[0]], f"take1 is take8 first row {frame}")

# warm ask costs <= 5% and ideally 0 ledger units; hits identical twice
warm = pipeline.build(lines, capacity=8)
specs = [{"frame": FRAMES[i], "budget": BUDGETS[i % 4], "take": 4}
         for i in range(8)]
first = [pipeline.search(warm, s)["hits"] for s in specs]
before = warm["budget"].units
second = [pipeline.search(warm, s)["hits"] for s in specs]
check(warm["budget"].units - before == 0, "warm asks spend zero units")
check(ids([h for grp in first for h in grp]) ==
      ids([h for grp in second for h in grp]), "warm answers identical")

# cache key must include budget: same frame/take, different budget -> different
diff_b = [pipeline.search(warm, {"frame": FRAMES[0], "budget": b, "take": 4})["hits"]
          for b in BUDGETS]
ref_b = [pack(records, {"frame": FRAMES[0], "budget": b, "take": 4})
         for b in BUDGETS]
check(all(ids(a) == ids(w) for a, w in zip(diff_b, ref_b)),
      "budget is part of the cache key")

# ---------------------------------------------------------------- 4. intake
print("== intake / dirty lines ==")
lines = batch_with_rejects(21, 380, 24)
ledger = Ledger()
state = pipeline.build(lines, capacity=8, budget=ledger)
report = pipeline.summarize(state)
check(report["accepted"] == 356, "accepted 356")
check(report["rejected"] == 24, "rejected 24")
check(sum(report["reject_reasons"].values()) == 24, "reasons sum 24")
check(set(report["reject_reasons"]) == set(REJECT_CODES), "all six reason codes")
check(all(v >= 0 for v in report["reject_reasons"].values()), "nonnegative reasons")
check(ledger.units <= 2268, f"intake units {ledger.units} <= 2268")
# rejected ids never appear anywhere
accepted_ids = {r["id"] for r in state["index"]["records"]}
check(len(accepted_ids) == 356 and max(accepted_ids) == 355, "ids dense 0..355")
check(len(index_mod.serialize(state["index"])) <= 16902, "payload <= 16902 bytes")

# all-dirty batch: frame layer stays empty, nothing accepted
faulty = pipeline.build(bad_lines())
fr = pipeline.summarize(faulty)
check(fr["rejected"] == 24 and fr["accepted"] == 0, "all-dirty: 24 refused")
check(fr["frames"] == 0 and faulty["index"]["postings"] == {},
      "all-dirty: frame layer untouched")
check(faulty["index"]["records"] == [], "all-dirty: no records")

# uppercase-phase variant lines are all refused
variant = []
for line in make_lines(14, 20):
    parts = line.split(",")
    parts[1] = parts[1].upper()
    variant.append(",".join(parts))
vs = pipeline.summarize(pipeline.build(variant))
check(vs["accepted"] == 0 and vs["rejected"] == 20, "uppercase phases refused")

# ---------------------------------------------------------------- 5. bad specs
print("== malformed questions leave no trace ==")
probe = pipeline.build(make_lines(22, 80), capacity=8)
before_text = pipeline.text(probe)
before_bytes = index_mod.serialize(probe["index"])
before_units = probe["budget"].units
before_stats = json.loads(before_text)
for spec in BAD_SPECS:
    ans = pipeline.search(probe, spec)
    check(ans["ok"] is False and ans["hits"] == [], f"refused: {spec!r}")
    check(isinstance(ans["reason"], str) and ans["reason"], "reason given")
after_text = pipeline.text(probe)
after_stats = json.loads(after_text)
check(after_text == before_text, "refusal does not move summary")
check(index_mod.serialize(probe["index"]) == before_bytes, "refusal does not move bytes")
check(probe["budget"].units == before_units, "refusal spends no units")
check(after_stats == before_stats, "no counter moved by refusal")
# an unknown but well-shaped frame is also refused
ans = pipeline.search(probe, {"frame": "F00059", "budget": 20000, "take": 4})
# F00059 may exist; instead build a guaranteed-absent frame
absent = next(f for f in FRAMES
              if f not in probe["index"]["vocab"]) if len(probe["index"]["vocab"]) < 60 \
    else "F99999"
ans2 = pipeline.search(probe, {"frame": absent, "budget": 20000, "take": 4})
check(ans2["ok"] is False, "unknown frame refused")

# ---------------------------------------------------------------- 6. summary
print("== summary shape ==")
lines = make_lines(15, 40)
state = pipeline.build(lines)
for _ in range(3):
    pipeline.search(state, make_specs(5, 1)[0])
report = pipeline.summarize(state)
check(set(report) == EXPECTED_FIELDS, "exactly 11 summary keys")
check(len(report) == 11, "summary length 11")
check(report["version"] == "7", "version 7")
records = parse_reference(lines)
check(report["frames"] == len({r["frame"] for r in records}), "frames match")
check(report["phases"] == len({r["phase"] for r in records}), "phases match")
check(report["accepted"] == 40 and report["rejected"] == 0, "clean counts")
counts = {}
for r in records:
    counts[r["phase"]] = counts.get(r["phase"], 0) + 1
check(report["top_phases"] ==
      sorted(counts, key=lambda k: (-counts[k], k))[:3], "top phases exact")
check(json.loads(pipeline.text(state))["shown"] == report["shown"], "text agrees")

# ---------------------------------------------------------------- 7. tenfold
print("== tenfold scale ==")
lines = batch_with_rejects(71, 3800, 240)
records = parse_reference(lines)
large = pipeline.build(lines, capacity=8)
scores = []
for spec in make_specs(201, 300):
    got = pipeline.search(large, spec)["hits"]
    want = pack(records, spec)
    g, w = {h["id"] for h in got}, {h["id"] for h in want}
    if not w:
        score = 1.0 if not g else 0.0
    elif not g:
        score = 0.0
    else:
        c = len(g & w)
        score = 0.0 if not c else 2 * (c / len(g)) * (c / len(w)) / (c / len(g) + c / len(w))
    scores.append(score)
check(round(sum(scores) / len(scores), 4) >= 0.95, "tenfold overlap >= 0.95")
check(large["budget"].units <= 16505, f"tenfold units {large['budget'].units}")
check(len(large["index"]["records"]) == 3560, "tenfold accepted 3560")
r = pipeline.summarize(large)
check(r["rejected"] == 240 and sum(r["reject_reasons"].values()) == 240,
      "tenfold rejected 240")
check(len(index_mod.serialize(large["index"])) > 0, "large payload renders")

# release every tenfold object so the memory block measures a fresh window
del lines, records, large, r, spec, got, want, g, w, c, score, scores
gc.collect()
mem_lines = batch_with_rejects(72, 3800, 240)
tracemalloc.start()
mem_state = pipeline.build(mem_lines, capacity=8)
for spec in make_specs(202, 100):
    pipeline.search(mem_state, spec)
peak = tracemalloc.get_traced_memory()[1]
tracemalloc.stop()
del mem_state, mem_lines
gc.collect()
check(peak <= 2122935, f"peak {peak} <= 2122935")

# ---------------------------------------------------------------- 8. budget edge values
print("== boundary values ==")
st = pipeline.build(make_lines(3, 100), capacity=8)
for good in (1000, 200000):
    check(pipeline.search(st, {"frame": FRAMES[0], "budget": good,
                               "take": 1})["ok"] is True, f"budget {good} ok")
for bad in (999, 200001):
    check(not pipeline.search(st, {"frame": FRAMES[0], "budget": bad,
                                   "take": 1})["ok"], f"budget {bad} refused")
for take in (1, 10):
    check(pipeline.search(st, {"frame": FRAMES[0], "budget": 10000,
                               "take": take})["ok"] is True, f"take {take} ok")
for take in (0, 11):
    check(not pipeline.search(st, {"frame": FRAMES[0], "budget": 10000,
                                   "take": take})["ok"], f"take {take} refused")
# bools must not slip past int checks
check(not pipeline.search(st, {"frame": FRAMES[0], "budget": 10000,
                               "take": False})["ok"], "take bool refused")

print()
if failures:
    print(f"{len(failures)} FAILURE(S)")
    sys.exit(1)
print("ALL HIDDEN-SCENARIO CHECKS PASSED")
