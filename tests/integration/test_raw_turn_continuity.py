"""Cross the raw image and bridge boundary with the same native turn."""

from __future__ import annotations

import json

import pytest

import app.modules.proxy.service as proxy
from app.modules.proxy.load_balancer import AccountSelection
from tests.integration.test_http_bridge_invalid_encrypted_content import _install
from tests.integration.test_http_responses_bridge import (
    _cleanup_http_bridge_sessions,  # noqa: F401 -- autouse fixture
    _FakeBridgeUpstreamWebSocket,
)
from tests.integration.test_proxy_transient_retry import _extract_events, _sse_event

pytestmark = pytest.mark.integration
NATIVE = "/backend-api/codex/responses"
HEADERS = {"session_id": "image-followup", "user-agent": "codex_exec/0.153.4"}


def _completed(response):
    assert response.status_code == 200
    events = _extract_events(response.text.splitlines())
    assert events and events[-1]["type"] == "response.completed"
    return events[-1]["response"]


@pytest.mark.parametrize("case", ["same", "other-thread", "failed", "raw"])
async def test_native_image_then_bridged_tool_result(async_client, monkeypatch, case):
    bridge = _FakeBridgeUpstreamWebSocket("resp_tool")
    owner, spare, connected = await _install(async_client, monkeypatch, [bridge], "imagefollow")
    calls = []
    selected = []
    call = {"type": "custom_tool_call", "call_id": "one", "name": "lookup", "input": "item"}
    comment = {"role": "assistant", "phase": "commentary", "content": [{"type": "output_text", "text": "Looking."}]}

    async def select(self, deadline, **kwargs):
        preferred = kwargs.get("preferred_account_id")
        selected.append(preferred)
        account = spare if len(selected) == 1 or preferred == spare.id else owner
        return AccountSelection(account=account, error_message=None, error_code=None)

    async def raw(payload, headers, access_token, account_id, **kwargs):
        calls.append(account_id)
        yield _sse_event({"type": "response.created", "response": {"id": "resp_image"}})
        if case == "failed":
            yield _sse_event(
                {
                    "type": "response.failed",
                    "response": {
                        "id": "resp_image",
                        "error": {"code": "invalid_request_error", "message": "Image rejected."},
                    },
                }
            )
            return
        yield _sse_event({"type": "response.completed", "response": {"id": "resp_image", "output": [comment, call]}})

    monkeypatch.setattr(proxy.ProxyService, "_select_account_with_budget", select)
    monkeypatch.setattr(proxy, "core_stream_responses", raw)
    headers = {**HEADERS, "thread-id": "shot"}
    history = [{"role": "user", "content": [{"type": "input_image", "image_url": "data:image/png;base64,YQ=="}]}]
    body = {"model": "gpt-6.3-astra", "instructions": "Continue.", "input": history, "stream": True}
    prior = await async_client.post(NATIVE, headers=headers, json=body)
    if case == "failed":
        assert _extract_events(prior.text.splitlines())[-1]["type"] == "response.failed"
    else:
        assert _completed(prior)["id"] == "resp_image"
    assert calls == [spare.chatgpt_account_id]
    headers["x-codex-turn-state"] = prior.headers["x-codex-turn-state"]
    if case == "other-thread":
        headers["thread-id"] = "other"
    history.extend(
        [comment, call, {"type": "custom_tool_call_output", "id": "out_1", "call_id": "one", "output": "ok"}]
    )
    if case == "raw":
        history.append(history[0])
    response = await async_client.post(NATIVE, headers=headers, json=body)
    if case == "raw":
        assert _completed(response)["id"] == "resp_image"
        assert calls == [spare.chatgpt_account_id] * 2
        assert not connected
        return
    if case in ("other-thread", "failed"):
        assert response.status_code == 502
        assert not connected
        return
    assert _completed(response)["id"] == "resp_tool_1"
    assert selected[-1] == spare.id
    assert connected == [spare.chatgpt_account_id]
    assert len(bridge.sent_text) == 1
    assert json.loads(bridge.sent_text[0])["input"] == history
