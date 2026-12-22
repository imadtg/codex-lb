"""Interrupt a real SQLite transaction, then race its successor against stale work."""

import asyncio
from itertools import product
from types import SimpleNamespace
from typing import cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.db.models import Base, HttpBridgeSessionRecord
from app.modules.proxy._service.http_bridge import helpers
from app.modules.proxy._service.support import _HTTPBridgeSession
from app.modules.proxy.durable_bridge_coordinator import DurableBridgeSessionCoordinator
from app.modules.proxy.durable_bridge_repository import DurableBridgeOperationEventInput
from tests.integration.test_virtual_writes import LIMIT, begin, claim

pytestmark = pytest.mark.integration


@pytest.fixture
async def connections(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/visibility.db", poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            tables = [t for t in Base.metadata.sorted_tables if t.name.startswith("http_bridge_")]
            await conn.run_sync(Base.metadata.create_all, tables=tables)
        yield engine
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    "fmt,cut,prefix", tuple(product(("rows", "chunks"), ("before", "after", "ack"), (False, True)))
)
async def test_commit_boundary(connections, fmt, cut, prefix):
    visible, resume = asyncio.Event(), asyncio.Event()

    class PausedSession(AsyncSession):
        async def commit(self):
            await self.flush()
            if cut != "before":
                await super().commit()
            visible.set()
            await resume.wait()
            if cut == "before":
                await super().commit()

    def store(session=AsyncSession):
        return DurableBridgeSessionCoordinator(async_sessionmaker(connections, class_=session, expire_on_commit=False))

    async def append(writer, ref, texts):
        fn = writer.append_operation_events if fmt == "rows" else writer.append_operation_event_chunk
        events = [DurableBridgeOperationEventInput(**ref, event_text=text) for text in texts]
        return await fn(events=events, max_bytes=LIMIT)

    reader = store()
    ref = await begin(reader, "a")
    initial = ["prefix"] if prefix else []
    if initial:
        assert await append(reader, ref, initial)
    batch = ["first", "second"]
    expected = initial + ([] if cut == "before" else batch)
    task = asyncio.create_task(append(store(PausedSession), ref, batch))
    successor = None
    try:
        async with asyncio.timeout(12):
            await visible.wait()
            assert await reader.get_operation_events(operation_id="a") == expected
            assert await reader.get_replayable_transcript(response_id="resp_a") is None
            successor = asyncio.create_task(claim(store(), "a"))
            await asyncio.sleep(0)
            if cut == "ack":
                resume.set()
                assert await task
            else:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            owner = await successor
            assert owner.owner_epoch == ref["owner_epoch"] + 1
            assert not await append(reader, ref, ["stale"])
            assert await append(reader, {**ref, "owner_epoch": owner.owner_epoch}, ["new"])
            assert await store().get_operation_events(operation_id="a") == [*expected, "new"]
            assert await store().get_replayable_transcript(response_id="resp_a") is None
    finally:
        resume.set()
        tasks = [t for t in (task, successor) if t]
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.parametrize("refused,occupied,replace", tuple(product((False, True), repeat=3)))
async def test_release_boundary(connections, monkeypatch, refused, occupied, replace):
    store = DurableBridgeSessionCoordinator(async_sessionmaker(connections, expire_on_commit=False))
    monkeypatch.setattr(helpers._service_get_settings(), "http_responses_session_bridge_instance_id", "lab")
    if occupied:
        ref = await begin(store, "a")
        session_id, epoch = ref["session_id"], ref["owner_epoch"]
    else:
        first = await claim(store, "a")
        session_id, epoch = first.session_id, first.owner_epoch
    if replace:
        await claim(store, "a")
    session = SimpleNamespace(durable_session_id=session_id, durable_owner_epoch=epoch, refused_empty_session=refused)
    service = SimpleNamespace(_durable_bridge=store, _background_cleanup_tasks=set())
    assert await helpers._release_http_bridge_session_durable_lease_resources(
        service, cast(_HTTPBridgeSession, session)
    )
    # A released row with no account can be hidden from normal routing.
    async with AsyncSession(connections) as db:
        current = await db.get(HttpBridgeSessionRecord, session_id)
        assert current and current.owner_epoch == epoch + int(replace)
        assert current.owner_instance_id == ("lab" if replace else None)
        assert bool(current.continuity_abandonment_scope) == (refused and not occupied and not replace)
