"""Intake for frame slice reports.

One slice is one comma separated line::

    frame,phase,cost,slot,kind

The frame is a five digit label such as ``F00123``, the cost is microseconds,
the slot is the worker the slice ran on and the kind is one of the three the
budget knows.  A line is taken whole or refused under the code of the first rule
it broke; every code is always present in the reason map, zero counts included.
"""

from __future__ import annotations

import re

from . import (COST_HI, COST_LO, KIND_WEIGHT, KINDS, PHASES, REJECT_CODES,
               SLOT_MAX, Ledger)

_FRAME = re.compile(r"^F[0-9]{5}$")


def weight_of(kind):
    """Precedence of one slice, small first."""
    return KIND_WEIGHT[kind]


def read(lines, ledger=None):
    """Turn raw lines into accepted rows; returns ``(records, reasons)``."""
    ledger = ledger if ledger is not None else Ledger()
    records = []
    reasons = {code: 0 for code in REJECT_CODES}

    def refuse(code):
        reasons[code] += 1

    for line in lines:
        ledger.spend(1)
        parts = line.strip().split(",")
        if len(parts) != 5:
            refuse("bad_fields")
            continue
        frame, phase, cost, slot, kind = parts
        if not _FRAME.match(frame):
            refuse("bad_frame")
            continue
        if phase not in PHASES:
            refuse("bad_phase")
            continue
        if not cost.isdigit() or not COST_LO <= int(cost) <= COST_HI:
            refuse("bad_cost")
            continue
        cost = int(cost)
        if not slot.isdigit() or not 0 <= int(slot) <= SLOT_MAX:
            refuse("bad_slot")
            continue
        slot = int(slot)
        if kind not in KINDS:
            refuse("bad_kind")
            continue
        ledger.spend(2)
        records.append({
            "id": len(records),
            "frame": frame,
            "phase": phase,
            "cost": cost,
            "slot": slot,
            "kind": kind,
            "weight": weight_of(kind),
        })
    return records, reasons
