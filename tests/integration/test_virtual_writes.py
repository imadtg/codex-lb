"""Schedule real bridge batch writes and verify recovery through fresh SQLite connections."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.db.models import Base
from app.modules.proxy.durable_bridge_coordinator import DurableBridgeSessionCoordinator
from app.modules.proxy.http_bridge_event_batcher import HttpBridgeOperationEventBatcher
from scripts.virtual_lifecycle import write_paths

pytestmark = pytest.mark.integration
LIMIT = 8192


async def claim(store, key):
    return await store.claim_live_session(
        session_key_kind="session_header",
        session_key_value=key,
        api_key_id=None,
        instance_id="lab",
        owner_process_epoch="process",
        lease_ttl_seconds=120,
        account_id=None,
        model="gpt-5.4",
        service_tier=None,
        latest_turn_state=None,
        latest_response_id=None,
        allow_takeover=True,
    )


async def begin(store, key):
    owner = await claim(store, key)
    ref = dict(operation_id=key, session_id=owner.session_id, instance_id="lab", owner_epoch=owner.owner_epoch)
    assert await store.record_operation(
        **ref,
        request_fingerprint=key,
        account_id=None,
        model="gpt-5.4",
        parent_response_id=None,
        request_text="request-" + key,
    )
    assert await store.update_operation(**ref, state="acknowledged", response_id="resp_" + key)
    return ref


def terminal(key):
    return f'data: {{"type":"response.completed","response":{{"id":"resp_{key}"}}}}\n\n'


@pytest.mark.parametrize("name", write_paths())
async def test_write_schedule(tmp_path, monkeypatch, name):
    await exercise(tmp_path, monkeypatch, name)


async def exercise(tmp_path, monkeypatch, name):
    path = write_paths()[name]
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/events.db", poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    store = DurableBridgeSessionCoordinator(factory)
    batcher = HttpBridgeOperationEventBatcher(
        store,
        batch_size=1,
        flush_interval_seconds=60,
        max_bytes=LIMIT,
        spool_format=path.format,
        terminal_append_timeout_seconds=10,
    )
    entered, write, written, ack = (asyncio.Event() for _ in range(4))
    finalized = {key: asyncio.Event() for key in ("a", "b")}
    observed = []
    original_finalize = store.finalize_operation_event_spool
    method = "append_operation_events" if path.format == "rows_v1" else "append_operation_event_chunk"
    append = getattr(store, method)

    async def pause(*, events, max_bytes):
        if events[0].event_text != "boundary":
            return await append(events=events, max_bytes=max_bytes)
        entered.set()
        try:
            await write.wait()
            ok = await append(events=events, max_bytes=max_bytes)
            observed.append(("write", ok))
            written.set()
            await ack.wait()
            observed.append(("ack", ok))
            return ok
        except asyncio.CancelledError:
            observed.append(("cancel", None))
            raise

    async def finalize(**kwargs):
        ok = await original_finalize(**kwargs)
        if ok:
            finalized[kwargs["operation_id"]].set()
        return ok

    terminal_writes = []
    for name in ("append_terminal_operation_event", "append_terminal_operation_chunk"):
        spy = AsyncMock(wraps=getattr(store, name))
        monkeypatch.setattr(store, name, spy)
        terminal_writes.append(spy)
    monkeypatch.setattr(store, method, pause)
    monkeypatch.setattr(store, "finalize_operation_event_spool", finalize)
    try:
        async with engine.begin() as conn:
            tables = [table for table in Base.metadata.sorted_tables if table.name.startswith("http_bridge_")]
            await conn.run_sync(Base.metadata.create_all, tables=tables)
        a, b = await begin(store, "a"), await begin(store, "b")
        prefix = [f"prefix-{i}" for i in range(path.prefix)]
        async with asyncio.timeout(15):
            for item in prefix:
                await batcher.enqueue(**a, event_text=item)
            assert await batcher.flush_pending_operation(operation_id="a")
            await batcher.enqueue(**a, event_text="boundary")
            await entered.wait()
            # The extracted batch can still own an operation whose queue is now empty.
            await batcher.enqueue(**b, event_text="peer")
            if path.tail:
                await batcher.enqueue(**a, event_text="tail")
            assert await batcher.pending_operation_ids() == {"a", "b"}
            current = a
            for step in path.steps:
                if step == "claim":
                    successor = await claim(store, "a")
                    assert successor.session_id == a["session_id"] and successor.owner_epoch == a["owner_epoch"] + 1
                    await batcher.advance_session_owner_epoch(
                        session_id=successor.session_id,
                        instance_id="lab",
                        previous_owner_epoch=a["owner_epoch"],
                        new_owner_epoch=successor.owner_epoch,
                    )
                    current = {**a, "owner_epoch": successor.owner_epoch}
                elif step == "cancel":
                    await batcher.close()
                    assert observed[-1] == ("cancel", None)
                elif step == "write":
                    write.set()
                    await written.wait()
                    assert observed == [("write", path.stored)], "wrong owner accepted batch"
                else:
                    ack.set()
                    assert await batcher.flush_pending_operation(operation_id="a") == path.replayable
                    assert observed[-1] == ("ack", path.stored)
                assert await store.get_replayable_transcript(response_id="resp_a") is None

            for ref, complete in ((a, path.replayable), (b, True)):
                key = ref["operation_id"]
                result = await batcher.append_terminal_event(
                    **ref,
                    state="completed",
                    event_text=terminal(key),
                    max_bytes=LIMIT,
                    response_id="resp_" + key,
                )
                assert (result.persisted, result.settlement_required) == (complete, not complete), "unsafe settlement"
                if complete:
                    await finalized[key].wait()
                else:
                    assert not any(spy.called for spy in terminal_writes), "unsafe settlement after dropped write"
                    assert not finalized[key].is_set()
                    await batcher.settle_terminal_event(
                        **current,
                        state="completed",
                        response_id="resp_a",
                        expected_response_id="resp_a",
                    )
                    assert not await original_finalize(**current, expected_state="completed"), (
                        "resurrected incomplete turn"
                    )
            assert not await batcher.pending_operation_ids()
        await batcher.close()
        cold = DurableBridgeSessionCoordinator(factory)
        tail = ["tail"] if path.tail else []
        expected = {
            "a": prefix + (["boundary"] if path.stored else []) + (tail + [terminal("a")] if path.replayable else []),
            "b": ["peer", terminal("b")],
        }
        for key, events in expected.items():
            complete = key == "b" or path.replayable
            row = await cold.get_operation(operation_id=key)
            assert row and row.state == "completed" and row.response_id == "resp_" + key
            assert row.event_spool_complete == complete
            assert await cold.get_operation_events(operation_id=key) == events, "changed durable events"
            chain = await cold.get_replayable_transcript(response_id="resp_" + key)
            if complete:
                assert chain and len(chain) == 1 and chain[0].events == tuple(events), "changed replay"
                assert chain[0].operation.request_text == "request-" + key
            else:
                assert chain is None, "replayed incomplete turn"
    finally:
        write.set()
        ack.set()
        await batcher.close()
        await engine.dispose()
