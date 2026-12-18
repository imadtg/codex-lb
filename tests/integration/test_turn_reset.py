import time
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
