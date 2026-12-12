"""Extra edge cases beyond the main verification sweep."""

from __future__ import annotations

import json
import random
import sys

sys.path.insert(0, "/home/zq/feedback/uidreczz28kQ3ZLiP2g/src")

from framebudget import pipeline, index as index_mod, Ledger
from framebudget.cache import Cache
from framebudget import query as query_mod

failures = []


def check(cond, label):
    if not cond:
        failures.append(label)
        print("FAIL:", label)


FRAMES = tuple('F%05d' % n for n in range(0, 60))
PHASES = ('input', 'physics', 'render', 'net', 'audio')
KINDS = ('hard', 'fixed', 'soft')
COSTS = (100, 400, 900, 1600, 2500, 4000, 6000, 9000, 13000, 18000, 24000, 32000,
         45000, 60000, 80000, 90000)


def make_lines(seed, n):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        kind = rng.choices(KINDS, weights=(3, 4, 3))[0]
        out.append(",".join((rng.choice(FRAMES), rng.choice(PHASES),
                             str(rng.choice(COSTS)), str(rng.randrange(8)), kind)))
    return out


# 1. empty batch
st = pipeline.build([])
r = pipeline.summarize(st)
check(r["accepted"] == 0 and r["rejected"] == 0 and r["frames"] == 0,
      "empty batch summary zeroes")
check(r["top_phases"] == [] and r["phases"] == 0, "empty batch no phases")
check(len(json.loads(pipeline.text(st))) == 11, "empty batch still 11 keys")
b = index_mod.serialize(st["index"])
check(index_mod.deserialize(b)["postings"] == {}, "empty round trip")
ans = pipeline.search(st, {"frame": FRAMES[0], "budget": 20000, "take": 4})
check(ans["ok"] is False, "empty batch: unknown frame refused")

# 2. one giant frame: skip-don't-stop under a tight budget, many seeds
rng = random.Random(5)
lines = []
for _ in range(500):
    lines.append(",".join((FRAMES[0], rng.choice(PHASES),
                           str(rng.choice(COSTS)), str(rng.randrange(8)),
                           rng.choice(KINDS))))
st = pipeline.build(lines)
for budget in (6000, 20000, 45000, 90000):
    for take in (1, 2, 5, 10):
        spec = {"frame": FRAMES[0], "budget": budget, "take": take}
        hits = pipeline.search(st, spec)["hits"]
        check(len(hits) <= take and sum(h["cost"] for h in hits) <= budget,
              f"giant frame bounds b={budget} t={take}")
        # precedence invariant on the answer
        keys = [(h["weight"], -h["cost"], h["slot"], h["id"]) for h in hits]
        check(keys == sorted(keys), "giant frame answer ordered")
        # skip semantics: answer must not stop after first non-fitting row;
        # a tight budget still admits cheap rows later in the frame
        if take == 10:
            check(len(hits) >= 1, f"giant frame keeps something b={budget}")

# 3. LRU eviction order at small capacities
c = Cache(2)
c.store("a", [{"id": 1}])
c.store("b", [{"id": 2}])
c.fetch("a")  # a now most recent; b is LRU
c.store("c", [{"id": 3}])  # evicts b
check(c.keys() == ["a", "c"], "LRU evicts least recently used")
check(c.fetch("b") is None and c.stats()["misses"] >= 1, "evicted key misses")
check(c.fetch("a") == [{"id": 1}], "resident key fetches a copy")
# refresh on store of existing key
c.store("a", [{"id": 9}])
c.store("d", [{"id": 4}])  # capacity 2: c should be evicted now
check(c.keys() == ["a", "d"], "store refreshes recency")
check(c.fetch("a") == [{"id": 9}], "stored value updated")

# 4. zero-capacity cache: always miss, answers still right
st = pipeline.build(make_lines(9, 200), capacity=0)
check(st["cache"].capacity == 0, "capacity zero honored")
spec = {"frame": FRAMES[1], "budget": 45000, "take": 4}
h1 = pipeline.search(st, spec)["hits"]
h2 = pipeline.search(st, spec)["hits"]
check(h1 == h2 and st["cache"].stats()["hits"] == 0, "cap0 never hits")
check(st["cache"].stats()["misses"] == 2 and st["cache"].keys() == [],
      "cap0 retains nothing")

# 5. deep isolation: nested mutation of returned hits
st = pipeline.build(make_lines(10, 200), capacity=8)
spec = {"frame": FRAMES[2], "budget": 90000, "take": 4}
h = pipeline.search(st, spec)["hits"]
h[0]["cost"] = -1
h2 = pipeline.search(st, spec)["hits"]
check(all(x["cost"] > 0 for x in h2), "nested mutation isolated")

# 6. ledger reset
lg = Ledger()
lg.spend(5)
lg.reset()
check(lg.units == 0, "ledger reset")
lg.spend(-3)
check(lg.units == 0, "non-positive spend ignored")

# 7. query.run directly without cache involvement still validates via check
ok, _ = query_mod.check({"frame": FRAMES[0], "budget": 20000, "take": 4},
                        vocab=tuple(FRAMES))
check(ok, "known frame passes check")
ok, _ = query_mod.check({"frame": "F00099", "budget": 20000, "take": 4},
                        vocab=tuple(FRAMES[:60]))
check(not ok, "unknown frame fails check")

# 8. repeated builds across many seeds keep budgets comfortable
for seed in range(100, 110):
    lines = make_lines(seed, 380)
    st = pipeline.build(lines, capacity=8)
    rng = random.Random(seed + 500)
    specs = [{"frame": rng.choice(FRAMES), "budget": rng.choice((6000, 20000, 45000, 90000)),
              "take": rng.choice((1, 4, 8, 10))} for _ in range(30)]
    for s in specs:
        pipeline.search(st, s)
    check(st["budget"].units <= 262, f"seed {seed}: query units {st['budget'].units}")
    data = index_mod.serialize(st["index"])
    check(len(data) <= 16902, f"seed {seed}: payload {len(data)}")
    rt = index_mod.deserialize(data)
    check(index_mod.serialize(rt) == data, f"seed {seed}: round trip stable")

# 9. id ordering tie-break: identical weight/cost/slot rows keep arrival order
lines = [",".join((FRAMES[3], "render", "4000", "2", "hard")) for _ in range(6)]
st = pipeline.build(lines)
hits = pipeline.search(st, {"frame": FRAMES[3], "budget": 90000, "take": 10})["hits"]
check([h["id"] for h in hits] == [0, 1, 2, 3, 4, 5], "arrival tie-break by id")

# 10. whitespace-padded lines are accepted (strip semantics), non-string safety
lines = ["  F00001,render,4000,2,hard  ", "F00002,net,1600,0,soft"]
st = pipeline.build(lines)
check(st["stats"]["accepted"] == 2, "stripped lines accepted")

print()
print("FAILURE(S):", len(failures)) if failures else print("ALL EDGE CASES PASSED")
sys.exit(1 if failures else 0)
