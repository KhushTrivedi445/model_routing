"""Concurrency-safe budget ledger for model-router."""

import asyncio
from collections import defaultdict
import time
from typing import Any, Literal


class BudgetExceeded(Exception):
    """Raised when an operation would exceed or commits beyond the allowed budget."""
    pass


class Ledger:
    """Tracks token / unit costs and reservations safely under asyncio concurrency."""

    def __init__(
        self,
        budget_units: int = 2100,
        safety_cap_units: int = 1900,
        cheap_cost: int = 1,
        expensive_cost: int = 20,
    ) -> None:
        self.budget_units = budget_units
        self.safety_cap_units = safety_cap_units
        self.cheap_cost = cheap_cost
        self.expensive_cost = expensive_cost

        self._lock = asyncio.Lock()
        self.units_spent: int = 0
        self.units_reserved: int = 0
        self.failed_calls: int = 0

        self.first_call_time: float | None = None
        self.last_call_time: float | None = None

        # Per-document counters for successful calls only
        self._doc_cheap_calls: dict[str, int] = defaultdict(int)
        self._doc_expensive_calls: dict[str, int] = defaultdict(int)

    def _tier_cost(self, tier: Literal["cheap", "expensive"]) -> int:
        if tier == "cheap":
            return self.cheap_cost
        if tier == "expensive":
            return self.expensive_cost
        raise ValueError(f"Unknown tier: {tier}")

    async def reserve(self, tier: Literal["cheap", "expensive"]) -> bool:
        """Reserve units before calling a model tier.
        
        The timer starts when the first call is attempted.
        Cheap calls may use up to the full budget_units; expensive calls
        are bounded by safety_cap_units. Parallel reservations are checked
        so tasks cannot overspend together.
        """
        cost = self._tier_cost(tier)
        async with self._lock:
            now = time.monotonic()
            if self.first_call_time is None:
                self.first_call_time = now

            effective_cap = self.budget_units if tier == "cheap" else self.safety_cap_units

            if self.units_spent + self.units_reserved + cost > effective_cap:
                return False

            self.units_reserved += cost
            return True

    async def commit(self, doc_id: str, tier: Literal["cheap", "expensive"]) -> None:
        """Commit a successful call response.
        
        Converts the reservation into spent units and increments doc and last_call_time counters.
        """
        cost = self._tier_cost(tier)
        async with self._lock:
            if self.units_reserved < cost:
                raise BudgetExceeded(
                    f"Cannot commit {cost} units: only {self.units_reserved} units are currently reserved."
                )
            if self.units_spent + cost > self.budget_units:
                raise BudgetExceeded(
                    f"Cannot commit {cost} units: would exceed total budget {self.budget_units}."
                )

            self.units_reserved -= cost
            self.units_spent += cost

            if tier == "cheap":
                self._doc_cheap_calls[doc_id] += 1
            else:
                self._doc_expensive_calls[doc_id] += 1

            self.last_call_time = time.monotonic()

    async def release(self, tier: Literal["cheap", "expensive"]) -> None:
        """Release reservation after a failed call without charging."""
        cost = self._tier_cost(tier)
        async with self._lock:
            if self.units_reserved >= cost:
                self.units_reserved -= cost
            else:
                self.units_reserved = 0

            self.failed_calls += 1
            self.last_call_time = time.monotonic()

    async def remaining_units(self) -> int:
        """Return remaining unspent units against total budget."""
        async with self._lock:
            return max(0, self.budget_units - self.units_spent)

    async def can_afford(self, tier: Literal["cheap", "expensive"]) -> bool:
        """Check if ledger can afford a tier without creating a reservation."""
        cost = self._tier_cost(tier)
        async with self._lock:
            effective_cap = self.budget_units if tier == "cheap" else self.safety_cap_units
            return (self.units_spent + self.units_reserved + cost) <= effective_cap

    def elapsed_seconds(self) -> float:
        """Return elapsed duration between first attempt and last completion/failure."""
        if self.first_call_time is None:
            return 0.0
        end_time = self.last_call_time if self.last_call_time is not None else time.monotonic()
        return max(0.0, end_time - self.first_call_time)

    async def get_doc_counts(self, doc_id: str) -> tuple[int, int]:
        """Return (cheap_calls, expensive_calls) for a specific document."""
        async with self._lock:
            return self._doc_cheap_calls[doc_id], self._doc_expensive_calls[doc_id]

    async def summary(self) -> dict[str, Any]:
        """Return a dictionary summary of the ledger state."""
        async with self._lock:
            cheap_total = sum(self._doc_cheap_calls.values())
            expensive_total = sum(self._doc_expensive_calls.values())
            elapsed = 0.0
            if self.first_call_time is not None:
                end_time = self.last_call_time if self.last_call_time is not None else time.monotonic()
                elapsed = max(0.0, end_time - self.first_call_time)

            return {
                "units_spent": self.units_spent,
                "cheap_total": cheap_total,
                "expensive_total": expensive_total,
                "failed_calls": self.failed_calls,
                "elapsed_seconds": elapsed,
                "budget": self.budget_units,
                "remaining": max(0, self.budget_units - self.units_spent),
            }
