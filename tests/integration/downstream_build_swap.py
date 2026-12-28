"""One process of the isolated upstream → downstream → upstream comparison."""

import json
import os
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import select, update

import app.modules.proxy.service as proxy
from app.db.models import Account, AccountStatus, HttpBridgeOperationRecord, HttpBridgeSessionRecord
from app.db.session import SessionLocal, engine
from app.dependencies import get_proxy_service_for_app
from tests.integration.test_http_responses_bridge import (
    _cleanup_http_bridge_sessions,  # noqa: F401
    _FakeBridgeUpstreamWebSocket,
    _FakeUpstreamMessage,
    _import_account,
    _install_bridge_settings,
)
from tests.integration.test_proxy_transient_retry import _extract_events

pytestmark = pytest.mark.integration
PHASE = os.environ["DOWNSTREAM_SWAP_PHASE"]
STATE = Path(os.environ["CODEX_LB_DATA_DIR"]) / "conversation.json"


@pytest.fixture(autouse=True)
def temp_key_file():
    # All four processes share the same disposable encryption key.
    return STATE.parent / "test.key"


if PHASE != "seed":
    # The normal fixture creates a fresh schema. Later processes need the
    # upstream-written state including the original operation records.
    @pytest_asyncio.fixture
    async def _reset_db_state():
        database = engine.url.database
        assert database and STATE.exists() and Path(database) == STATE.parent / "test.db"
        yield


class _Interrupted(_FakeBridgeUpstreamWebSocket):
    async def send_text(self, text):
        self.sent_text.append(text)
        for frame in (
            {"type": "response.created", "response": {"id": "resp_partial", "status": "in_progress"}},
            {"type": "response.output_text.delta", "response_id": "resp_partial", "delta": "partial"},
        ):
            await self._messages.put(_FakeUpstreamMessage("text", text=json.dumps(frame)))
        await self._messages.put(_FakeUpstreamMessage("close", close_code=1011))


async def test_build_swap(async_client, app_instance, monkeypatch):
    _install_bridge_settings(monkeypatch, enabled=True)
    service = get_proxy_service_for_app(app_instance)
    connections = []
    scenario = ""

    async def connect(headers, access_token, account_id_header, **kwargs):
        socket = (
            _Interrupted()
            if PHASE == "recover" and scenario == "lost"
            else _FakeBridgeUpstreamWebSocket(f"resp_{PHASE}_{len(connections)}")
        )
        connections.append((account_id_header, socket))
        return socket

    async def fresh(self, target, **kwargs):
        return target

    monkeypatch.setattr(proxy.ProxyService, "_ensure_fresh_with_budget", fresh)
    monkeypatch.setattr(proxy, "connect_responses_websocket", connect)

    async def send(items, model="gpt-5.4", token=None):
        headers = {"session_id": "swap-test", "thread-id": scenario}
        if token:
            headers["x-codex-turn-state"] = token
        response = await async_client.post(
            "/backend-api/codex/responses",
            headers=headers,
            json={"model": model, "instructions": "Continue.", "input": items, "stream": True},
        )
        assert await service.drain_persistence_tasks(timeout_seconds=10)
        return response

    async def partial_identity():
        async with SessionLocal() as session:
            op = (
                await session.scalars(
                    select(HttpBridgeOperationRecord).where(HttpBridgeOperationRecord.response_id == "resp_partial")
                )
            ).one()
            assert op.parent_response_id is None
            return [op.operation_id, op.request_fingerprint]

    def completed(response):
        assert response.status_code == 200, response.text
        events = _extract_events(response.text.splitlines())
        assert events[-1]["type"] == "response.completed", events[-1]
        return events[-1]["response"]

    if PHASE == "seed":
        owner = await _import_account(async_client, "initial", "initial@example.com")
        state = {}
        for scenario in ("normal", "lost"):
            prefix = [
                {"type": "additional_tools", "role": "developer", "tools": [{"type": "custom", "name": "lookup"}]},
                {"type": "message", "role": "developer", "content": "Base instructions"},
            ]
            completed(await send([*prefix, {"role": "user", "content": "First task " + scenario}], "gpt-5.1"))
            short = [*prefix, {"role": "user", "content": "Locally summarized task " + scenario}]
            branch = completed(await send(short))
            state[scenario] = [*short, *branch["output"], {"role": "user", "content": "Continue."}]
        await _import_account(async_client, "replacement", "replacement@example.com")
        async with SessionLocal() as session:
            rows = (await session.scalars(select(HttpBridgeSessionRecord))).all()
            assert (
                sum(
                    row.session_key_kind in ("internal_model_parallel", "internal_unanchored_parallel")
                    and bool(row.latest_response_id)
                    for row in rows
                )
                == 2
            ), [(row.session_key_kind, row.model, row.latest_input_item_count) for row in rows]
            await session.execute(update(Account).where(Account.id == owner).values(status=AccountStatus.PAUSED))
            await session.commit()
        STATE.write_text(json.dumps(state))
        return

    state = json.loads(STATE.read_text())
    if PHASE == "recover":
        scenario = "normal"
        recovered = await send(state[scenario])
        result = completed(recovered)
        assert len(connections) == 1 and connections[0][0] == "replacement"
        wire = json.loads(connections[0][1].sent_text[0])
        assert "previous_response_id" not in wire and wire["input"] == state[scenario]
        state["token"] = recovered.headers["x-codex-turn-state"]
        state["result"] = result
        scenario = "lost"
        interrupted = await send(state[scenario])
        assert "partial" in interrupted.text and "stream_incomplete" in interrupted.text, interrupted.text
        assert len(connections) == 2 and all(len(s.sent_text) == 1 for _, s in connections)
        state["partial"] = await partial_identity()
        STATE.write_text(json.dumps(state))
    elif PHASE == "retry":
        scenario = "lost"
        retry = await send(state[scenario])
        assert not any(s.sent_text for _, s in connections)
        assert await partial_identity() == state["partial"]
        assert "upstream_operation_status_unknown" in retry.text, retry.text
    else:
        assert PHASE == "return"
        scenario = "normal"
        followup = {"role": "user", "content": "Next question."}
        full = [*state[scenario], *state["result"]["output"], followup]
        target = await service._durable_bridge.lookup_turn_state_target(turn_state=state["token"], api_key_id=None)
        assert target is not None and target.latest_response_id == state["result"]["id"]
        completed(await send(full, token=state["token"]))
        assert len(connections) == 1 and connections[0][0] == "replacement"
        wire = json.loads(connections[0][1].sent_text[0])
        if "previous_response_id" in wire:
            assert wire["previous_response_id"] == state["result"]["id"]
        else:
            assert wire["input"] == full
        assert wire["input"][-1] == followup
