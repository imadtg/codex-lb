"""Deliberate faults. Detection requires the intended assertion on an otherwise clean schedule."""

from dataclasses import replace

import pytest

from app.modules.proxy import api
from app.modules.proxy.durable_bridge_coordinator import DurableBridgeSessionCoordinator
from app.modules.proxy.http_bridge_event_batcher import HttpBridgeOperationEventBatcher
from scripts.virtual_lifecycle import CHALLENGES
from tests.integration import test_virtual_streams as streams
from tests.integration import test_virtual_writes as writes
from tests.integration.test_http_responses_bridge import _cleanup_http_bridge_sessions  # noqa: F401

pytestmark = pytest.mark.integration


async def test_cancel_challenge(tmp_path, monkeypatch):
    async def ignore_loss(self, operation_id, context):
        pass

    monkeypatch.setattr(HttpBridgeOperationEventBatcher, "_drop_failed_batch", ignore_loss)
    with pytest.raises(AssertionError, match="unsafe settlement"):
        await writes.exercise(tmp_path, monkeypatch, CHALLENGES["test_cancel_challenge"][1])


async def test_replay_challenge(tmp_path, monkeypatch):
    read = DurableBridgeSessionCoordinator.get_replayable_transcript

    async def truncate(self, **kwargs):
        turns = await read(self, **kwargs)
        if turns:
            return [replace(turns[0], events=turns[0].events[1:])]
        return turns

    monkeypatch.setattr(DurableBridgeSessionCoordinator, "get_replayable_transcript", truncate)
    with pytest.raises(AssertionError, match="changed replay"):
        await writes.exercise(tmp_path, monkeypatch, CHALLENGES["test_replay_challenge"][1])


async def test_isolation_challenge(app_instance, async_client, monkeypatch):
    normalize = api._normalize_public_responses_stream

    async def misroute(*args, **kwargs):
        async for frame in normalize(*args, **kwargs):
            yield frame.replace("resp_new", "resp_old")

    monkeypatch.setattr(api, "_normalize_public_responses_stream", misroute)
    with pytest.raises(AssertionError, match="wrong response owner"):
        await streams.exercise(app_instance, async_client, monkeypatch, CHALLENGES["test_isolation_challenge"][1])
