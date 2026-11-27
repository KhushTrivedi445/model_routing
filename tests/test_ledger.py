"""Unit tests for Ledger class."""

import asyncio
import pytest
from router.ledger import BudgetExceeded, Ledger


@pytest.mark.asyncio
async def test_charge_on_success_only():
    """Verify that units are only charged when committed on success."""
    ledger = Ledger(budget_units=100, safety_cap_units=80, cheap_cost=1, expensive_cost=20)
    assert ledger.units_spent == 0
    assert ledger.units_reserved == 0

    # Reserve cheap
    reserved = await ledger.reserve("cheap")
    assert reserved is True
    assert ledger.units_spent == 0
    assert ledger.units_reserved == 1

    # Commit success
    await ledger.commit("D-001", "cheap")
    assert ledger.units_spent == 1
    assert ledger.units_reserved == 0

    cheap_calls, expensive_calls = await ledger.get_doc_counts("D-001")
    assert cheap_calls == 1
    assert expensive_calls == 0


@pytest.mark.asyncio
async def test_no_charge_on_failure():
    """Verify that release on failure frees reservation without charging units."""
    ledger = Ledger(budget_units=100, safety_cap_units=80, cheap_cost=1, expensive_cost=20)

    # Reserve expensive
    reserved = await ledger.reserve("expensive")
    assert reserved is True
    assert ledger.units_spent == 0
    assert ledger.units_reserved == 20

    # Simulate failure
    await ledger.release("expensive")
    assert ledger.units_spent == 0
    assert ledger.units_reserved == 0
    assert ledger.failed_calls == 1

    cheap_calls, expensive_calls = await ledger.get_doc_counts("D-001")
    assert cheap_calls == 0
    assert expensive_calls == 0

    summary = await ledger.summary()
    assert summary["units_spent"] == 0
    assert summary["failed_calls"] == 1
    assert summary["expensive_total"] == 0


@pytest.mark.asyncio
async def test_reservation_blocks_overspend_under_100_concurrent_tasks():
    """Verify reservation blocks overspend under 100 concurrent tasks."""
    # Small budget: 50 units. Expensive cost: 20 units.
    # safety_cap_units: 40 units.
    # At most 2 expensive calls should be able to reserve/commit (2 * 20 = 40 <= 40).
    ledger = Ledger(budget_units=50, safety_cap_units=40, cheap_cost=1, expensive_cost=20)

    success_reservations = 0
    failed_reservations = 0

    async def worker(idx: int):
        nonlocal success_reservations, failed_reservations
        can_res = await ledger.reserve("expensive")
        if can_res:
            success_reservations += 1
            await asyncio.sleep(0.001)
            await ledger.commit(f"D-{idx}", "expensive")
        else:
            failed_reservations += 1

    # Launch 100 concurrent tasks
    tasks = [asyncio.create_task(worker(i)) for i in range(100)]
    await asyncio.gather(*tasks)

    # Only 2 should succeed (2 * 20 = 40 <= 40)
    assert success_reservations == 2
    assert failed_reservations == 98
    assert ledger.units_spent == 40
    assert ledger.units_reserved == 0
    assert ledger.units_spent <= ledger.safety_cap_units


@pytest.mark.asyncio
async def test_per_document_counters():
    """Verify counters for individual documents accurately reflect successful calls only."""
    ledger = Ledger(budget_units=100, safety_cap_units=100)

    # doc1: 2 cheap, 1 expensive
    for _ in range(2):
        assert await ledger.reserve("cheap") is True
        await ledger.commit("DOC-1", "cheap")

    assert await ledger.reserve("expensive") is True
    await ledger.commit("DOC-1", "expensive")

    # doc2: 1 cheap, 1 failed expensive
    assert await ledger.reserve("cheap") is True
    await ledger.commit("DOC-2", "cheap")

    assert await ledger.reserve("expensive") is True
    await ledger.release("expensive")

    doc1_c, doc1_e = await ledger.get_doc_counts("DOC-1")
    doc2_c, doc2_e = await ledger.get_doc_counts("DOC-2")

    assert doc1_c == 2
    assert doc1_e == 1
    assert doc2_c == 1
    assert doc2_e == 0


@pytest.mark.asyncio
async def test_timer_starts_at_first_call():
    """Verify timer starts when first call is attempted and tracks elapsed seconds."""
    ledger = Ledger(budget_units=100, safety_cap_units=100)
    assert ledger.first_call_time is None
    assert ledger.last_call_time is None
    assert ledger.elapsed_seconds() == 0.0

    # First call attempted
    res = await ledger.reserve("cheap")
    assert res is True
    assert ledger.first_call_time is not None
    t0 = ledger.first_call_time

    await asyncio.sleep(0.05)
    await ledger.commit("D-1", "cheap")
    assert ledger.last_call_time is not None
    assert ledger.last_call_time > t0

    elapsed = ledger.elapsed_seconds()
    assert elapsed >= 0.04


@pytest.mark.asyncio
async def test_cheap_can_use_full_budget():
    """Verify cheap calls may use up to budget_units even if past safety_cap_units."""
    # budget_units=5, safety_cap_units=3
    ledger = Ledger(budget_units=5, safety_cap_units=3, cheap_cost=1, expensive_cost=2)

    # 3 cheap calls reach safety cap
    for i in range(3):
        assert await ledger.reserve("cheap") is True
        await ledger.commit(f"D-{i}", "cheap")

    assert ledger.units_spent == 3

    # Expensive call should fail (needs 2 units -> 3 + 2 = 5 > safety_cap 3)
    assert await ledger.reserve("expensive") is False

    # Cheap call should succeed up to budget_units (3 + 1 = 4 <= 5)
    assert await ledger.reserve("cheap") is True
    await ledger.commit("D-3", "cheap")

    # Another cheap call
    assert await ledger.reserve("cheap") is True
    await ledger.commit("D-4", "cheap")

    # Exceeded budget
    assert await ledger.reserve("cheap") is False


@pytest.mark.asyncio
async def test_budget_exceeded_exception_on_overcommit():
    """Verify BudgetExceeded exception is raised if commit is invalid."""
    ledger = Ledger(budget_units=10, safety_cap_units=10)
    # Commit without reservation should raise BudgetExceeded
    with pytest.raises(BudgetExceeded):
        await ledger.commit("D-1", "cheap")
