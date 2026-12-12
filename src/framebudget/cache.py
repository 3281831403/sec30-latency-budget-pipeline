"""Bounded store for assembled frame lanes.

Keys are the triple a caller asks with (frame, budget, take).  When a fresh key
arrives at a full store the least recently used resident leaves.

A lane is never handed out by reference: every store keeps its own copy and
every fetch returns fresh dicts, so a caller that edits its answer cannot poison
the next one.  At capacity zero nothing is ever retained, so every question is a
miss but answers stay correct.
"""

from __future__ import annotations

from collections import OrderedDict


def _copy(rows):
    return [dict(row) for row in rows]


class Cache:
    """A small key/value store with a resident cap."""

    def __init__(self, capacity=8):
        self.capacity = max(0, int(capacity))
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0

    def fetch(self, key):
        if key in self._data:
            self.hits += 1
            self._data.move_to_end(key)
            return _copy(self._data[key])
        self.misses += 1
        return None

    def store(self, key, rows):
        if self.capacity == 0:
            return
        rows = _copy(rows)
        if key in self._data:
            self._data.move_to_end(key)
            self._data[key] = rows
            return
        if len(self._data) >= self.capacity:
            self._data.popitem(last=False)
        self._data[key] = rows

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return list(self._data)
