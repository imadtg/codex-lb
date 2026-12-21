import time
from typing import cast
from uuid import uuid4

import pytest

from app.core.clients.proxy import filter_inbound_headers
from app.core.clients.proxy_websocket import filter_inbound_websocket_headers
from app.modules.proxy import turn_reset
from tests.integration.test_http_promotion_accounting import _key

pytestmark = pytest.mark.integration


async def test_read_requires_authorized_matching_scope_and_current_visibility(async_client, monkeypatch):
    url = "/backend-api/codex/turn-reset"
    first = await _key(async_client, "first")
    second = await _key(async_client, "second")
    client, thread, turn = (str(uuid4()) for _ in range(3))
    ids = {turn_reset.CLIENT_HEADER: client, turn_reset.THREAD_HEADER: thread, turn_reset.TURN_HEADER: turn}
    assert not filter_inbound_headers(ids)
    assert not filter_inbound_websocket_headers(ids)
    headers = {"Authorization": "Bearer " + first["key"], **ids}
    reset = int(time.time()) + 3600
    receipt = turn_reset.subscribe(first["id"], client, dict(thread_id=thread, turn_id=turn))
    assert receipt
    receipt.record(reset)
    assert (await async_client.get(url, headers=ids)).status_code == 401
    for change in [{"Authorization": "Bearer " + second["key"]}, *[{k: str(uuid4())} for k in ids]]:
        denied = await async_client.get(url, headers={**headers, **change})
        assert denied.status_code == 204 and not denied.content
    for path in [url, url + "/"]:
        r = await async_client.get(path, headers=headers)
        assert r.status_code == 200 and r.json() == {"resets_at": reset}
        assert r.headers["cache-control"] == "no-store"

    async def hidden(api_key):
        return True

    monkeypatch.setattr("app.modules.proxy.api._hide_upstream_quota_for_api_key_clients", hidden)
    assert (await async_client.get(url, headers=headers)).status_code == 204


@pytest.mark.parametrize("provider_id", [None, "other"])
async def test_late_raised_reset_identity(async_client, monkeypatch, provider_id):
    from app.core.clients.proxy import ProxyResponseError
    from app.core.errors import OpenAIErrorEnvelope
    from app.core.utils.sse import format_sse_event, parse_sse_data_json
    from app.modules.proxy.service import ProxyService

    key = await _key(async_client, "stream")
    client, thread, turn = (str(uuid4()) for _ in range(3))
    headers = {"Authorization": "Bearer " + key["key"], turn_reset.CLIENT_HEADER: client}
    reset = int(time.time()) + 3600
    calls = 0

    async def stream(*args, **kwargs):
        nonlocal calls
        calls += 1
        yield format_sse_event({"type": "response.created", "response": {"id": "first"}})
        yield format_sse_event({"type": "response.output_text.delta", "delta": "one"})
        raise ProxyResponseError(
            429,
            cast(
                OpenAIErrorEnvelope,
                {
                    "error": {"code": "usage_limit_reached", "message": "Usage limit reached", "resets_at": reset},
                    "response": {"id": provider_id} if provider_id else {},
                },
            ),
        )

    monkeypatch.setattr(ProxyService, "stream_http_responses", stream)
    response = await async_client.post(
        "/backend-api/codex/responses",
        headers=headers,
        json={
            "model": "gpt-5.4",
            "input": "test",
            "stream": True,
            "client_metadata": {"thread_id": thread, "turn_id": turn, "x-codex-turn-metadata": "{}"},
        },
    )
    assert response.status_code == 200 and calls == 1
    events = [
        event
        for block in response.text.split("\n\n")
        if (event := parse_sse_data_json(block)) and event.get("type") != "codex.keepalive"
    ]
    assert [e["type"] for e in events] == ["response.created", "response.output_text.delta", "response.failed"]
    failure = events[-1]["response"]
    assert isinstance(failure, dict) and failure["id"] == (provider_id or "first")
    result = await async_client.get(
        "/backend-api/codex/turn-reset",
        headers={
            **headers,
            turn_reset.THREAD_HEADER: thread,
            turn_reset.TURN_HEADER: turn,
        },
    )
    if provider_id:
        assert result.status_code == 204
    else:
        assert result.json() == {"resets_at": reset}
