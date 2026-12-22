"""A cold reader can only use unique, scoped and current evidence."""

import json
from itertools import product
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import HttpBridgeSessionRecord
from app.modules.proxy.durable_bridge_coordinator import DurableBridgeSessionCoordinator
from app.modules.proxy.durable_bridge_repository import durable_bridge_api_key_scope, durable_bridge_hash
from app.modules.proxy.http_bridge_event_batcher import HttpBridgeOperationEventBatcher
from tests.integration.test_transaction_boundaries import connections as connections
from tests.integration.test_virtual_writes import claim
from tests.simulation.virtual_time import VirtualClock

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    "length,variant", tuple(product((1, 401, 905), ("valid", "pending", "wrong", "absent", "ambiguous", "foreign")))
)
async def test_cold_proof(connections, length, variant):
    store = DurableBridgeSessionCoordinator(async_sessionmaker(connections, expire_on_commit=False))
    prefixes = [(i, str(i)) for i in range(1, length + 1)]
    calls = {"a": "custom_tool_call"} if variant == "pending" else {}
    async with AsyncSession(connections) as db:
        for idx, count in enumerate([length, 1] if variant == "ambiguous" else [length]):
            key = f"branch-{idx}"
            manifest = {"response_id": "r" if variant != "wrong" else "old", "calls": calls}
            db.add(
                HttpBridgeSessionRecord(
                    session_key_kind="internal_model_parallel",
                    session_key_value=key,
                    session_key_hash=durable_bridge_hash(key),
                    api_key_scope=durable_bridge_api_key_scope("foreign" if variant == "foreign" else None),
                    account_id="owner",
                    latest_response_id="r",
                    latest_input_item_count=count,
                    latest_input_full_fingerprint=str(count),
                    latest_pending_tool_calls_json=None if variant == "absent" else json.dumps(manifest),
                )
            )
        await db.commit()
    history = await store.lookup_completed_history(api_key_id=None, prefixes=prefixes)
    if variant in ("valid", "pending"):
        assert history and (history.input_count, history.pending_tool_calls) == (length, calls)
    else:
        assert history is None


@pytest.mark.parametrize("scope,advance", tuple(product(("same", "other", "response", "epoch"), (False, True))))
async def test_anchor_lifetime(connections, scope, advance):
    factory = async_sessionmaker(connections, expire_on_commit=False)
    store = DurableBridgeSessionCoordinator(factory)
    row = await claim(store, "origin")
    await store.register_previous_response_id(
        session_id=row.session_id,
        instance_id="lab",
        owner_epoch=row.owner_epoch,
        api_key_id=None,
        response_id="r",
        lease_ttl_seconds=120,
        input_item_count=4,
        input_full_fingerprint="proof",
        pending_tool_calls={},
        logical_thread_key="thread",
    )
    if advance:
        await claim(store, "origin")
    cold = DurableBridgeSessionCoordinator(factory)
    for kind, turn in (("thread_header", None), ("session_header", None), ("thread_header", "unknown")):
        lookup = await cold.lookup_request_targets(
            session_key_kind=kind,
            session_key_value="thread",
            api_key_id=None,
            turn_state=turn,
            session_header=None,
            previous_response_id=None,
        )
        if kind == "thread_header" and turn is None:
            assert lookup and lookup.session_id == row.session_id
        else:
            assert lookup is None
    cleared = await cold.clear_live_session_response_anchor_if_matches(
        session_id=row.session_id,
        instance_id="lab",
        owner_epoch=row.owner_epoch - int(scope == "epoch"),
        api_key_id="other" if scope == "other" else None,
        response_id="old" if scope == "response" else "r",
    )
    allowed = not advance and scope == "same"
    assert (cleared is not None) == allowed
    assert await store.session_latest_continuity(session_id=row.session_id) == (None if allowed else "r", None)
    released = await store.release_live_session(
        session_id=row.session_id, instance_id="lab", owner_epoch=row.owner_epoch, draining=False
    )
    assert released and released.owner_epoch == row.owner_epoch + int(advance)
    assert released.owner_instance_id == ("lab" if advance else None)


@pytest.mark.parametrize("count,elapsed,fail", tuple(product((1, 2), (0, 1), (False, True))))
async def test_queue_progress(monkeypatch, count, elapsed, fail):
    clock = VirtualClock()
    backend = AsyncMock()
    backend.append_operation_events.return_value = not fail
    batch = HttpBridgeOperationEventBatcher(
        backend, max_bytes=4096, batch_size=2, clock=clock, flush_interval_seconds=1
    )
    # Step the scheduler explicitly so a real task cannot drain the queue between cuts.
    monkeypatch.setattr(batch, "_ensure_task", lambda: None)

    async def append(key):
        await batch.enqueue(operation_id=key, session_id="s", owner_epoch=1, instance_id="lab", event_text=key)

    for _ in range(count):
        await append("a")
    clock.advance(elapsed)
    ready, delay = await batch._ready_queues()
    due = count == 2 or elapsed == 1
    assert [k for k, _ in ready] == (["a"] if due else [])
    assert delay == (None if due else 1)
    assert await batch.flush_pending_operation(operation_id="a") == (not fail)
    # A failed write poisons exactly its own attempt until settlement.
    await append("a")
    await append("b")
    backend.append_operation_events.return_value = True
    assert await batch.flush_pending_operation(operation_id="a") == (not fail)
    assert await batch.flush_pending_operation(operation_id="b")
    assert [call.kwargs["events"][0].operation_id for call in backend.append_operation_events.await_args_list] == (
        ["a", "b"] if fail else ["a", "a", "b"]
    )
    await batch.close()
