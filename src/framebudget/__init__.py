"""Frame budgets over one tick window.

Stages pass plain dicts around; these shapes are the frozen contract:

    Record = {"id": int, "frame": str, "phase": str, "cost": int, "slot": int,
              "kind": str, "weight": int}
    Hit    = the same keys as Record
    Spec   = {"frame": str, "budget": int, "take": int}

One line is one slice of work inside one frame.  A slice is measured in
microseconds and carries a kind, and the kind is what decides who is served
first when the frame runs short: a hard slice is owed, a fixed slice is paid
either way, a soft slice is dropped before it starts.

``weight`` is that precedence as a number, small first, so one sort settles the
order of a frame.

Every stage charges the ledger it was handed and nothing else; a call without
one bills a throw-away ledger, so no total survives between calls.
"""

from __future__ import annotations

__all__ = ["Ledger", "PHASES", "KINDS", "KIND_WEIGHT", "COST_LO", "COST_HI",
           "SLOT_MAX", "REJECT_CODES", "__version__"]

__version__ = "7"

PHASES = ("input", "physics", "render", "net", "audio")

KINDS = ("hard", "fixed", "soft")

# Small first: a hard slice is owed before a fixed one, which is owed before a
# soft one, so one ascending sort settles a frame.
KIND_WEIGHT = {"hard": 0, "fixed": 1, "soft": 2}

COST_LO = 100
COST_HI = 90000

SLOT_MAX = 7

# Refusal codes in the order the intake rules are tried, first break wins.
REJECT_CODES = ("bad_fields", "bad_frame", "bad_phase", "bad_cost",
                "bad_slot", "bad_kind")


class Ledger:
    """Accumulates abstract work units for the stages that touch rows."""

    __slots__ = ("units",)

    def __init__(self):
        self.units = 0

    def spend(self, amount=1):
        amount = int(amount)
        if amount > 0:
            self.units += amount

    def reset(self):
        self.units = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Ledger(units=%d)" % self.units
