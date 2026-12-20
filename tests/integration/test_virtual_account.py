"""Cross conversation faults with persisted pool changes and subsequent native retries."""

import json
import os
import random
import time
from contextlib import nullcontext
from pathlib import Path

import pytest
from sqlalchemy import select

import app.core.balancer.logic as logic
import app.modules.proxy.service as proxy
from app.core.crypto import TokenEncryptor
from app.db.models import Account, AccountStatus
from app.db.session import SessionLocal
from app.modules.proxy.account_cache import get_account_selection_cache
from app.modules.usage.repository import UsageRepository
from scripts.continuity_benchmark import Meter, measure
from scripts.continuity_lab import Provider
from scripts.virtual_account import advance, predict
from scripts.virtual_conversation import bridge_paths, fence_paths, fresh_after_fence, replay
from scripts.virtual_routes import owner_paths, route_plan
from tests.integration.test_continuity_lab import make_bridge
from tests.integration.test_http_responses_bridge import (
    _cleanup_http_bridge_sessions,  # noqa: F401
    _client_reporting_committed_stream_failures,
    _encode_jwt,
    _import_account,
)

pytestmark = pytest.mark.integration
IMAGE = {"type": "input_image", "image_url": "data:image/png;base64,AA=="}


async def install(pool, epoch):
    """Materialize a provider refresh without stubbing selection, routing or settlement."""
    async with SessionLocal() as db:
        rows = (await db.scalars(select(Account).order_by(Account.chatgpt_account_id))).all()
        assert len(rows) == len(pool)
        for row, member in zip(rows, pool, strict=True):
            row.status = {
                "paused": AccountStatus.PAUSED,
                "removed": AccountStatus.DEACTIVATED,
                "revoked": AccountStatus.REAUTH_REQUIRED,
                "expired": AccountStatus.REAUTH_REQUIRED,
                "warning": AccountStatus.REAUTH_REQUIRED,
                "valid": AccountStatus.ACTIVE,
            }[member.credential]
            if member.credential == "revoked":
                row.deactivation_reason = "Authentication token revoked - re-login required"
            if member.credential in ("expired", "warning"):
                expires = epoch + (3600 if member.credential == "warning" else -7200)
                row.access_token_encrypted = TokenEncryptor().encrypt(_encode_jwt({"exp": expires}))
            if member.primary:
                row.status = AccountStatus.RATE_LIMITED
                row.reset_at = epoch + member.primary * 3600
        await db.commit()
        for row, member in zip(rows, pool, strict=True):
            if member.primary and member.measured:
                await UsageRepository(db).add_entry(
                    account_id=row.id, used_percent=100, window="primary", window_minutes=300, reset_at=row.reset_at
                )
        ids = [row.chatgpt_account_id for row in rows]
    get_account_selection_cache().invalidate()
    return ids


def visible(items):
    # IDs on these items belong to the old provider. Tool call IDs remain mandatory.
    return [
        {k: v for k, v in item.items() if k != "id"} if item.get("type") in ("web_search_call", "message") else item
        for item in items
    ]


@pytest.mark.parametrize(
    "seed", json.loads(os.environ["LAB_ROUTE_SEEDS"]) if "LAB_ROUTE_SEEDS" in os.environ else range(6)
)
async def test_virtual_account_requests(app_instance, monkeypatch, seed):
    now = int(time.time())
    monkeypatch.setattr(time, "time", lambda: float(now))
    plan, pool, retries, scope = route_plan(seed)
    epoch = now
    windows = {name: epoch + member.primary * 3600 for name, member in zip(("lab-a", "lab-b"), pool)}
    monkeypatch.setattr(logic, "random", random.Random(seed))
    prefixes = {}

    class AccountMeter(Meter):
        def attempt(self, account, body, lite):
            self.reset = windows.get(account, epoch + 3600)
            if self.step == "retry":
                # Direct HTTP can leave the bridge with an older, still valid prefix.
                reply = Provider.attempt(self, account, body, lite)
            else:
                reply = super().attempt(account, body, lite)
            terminal = reply[1][-1]
            if terminal["type"] == "response.completed":
                response = terminal["response"]
                anchor = body.get("previous_response_id")
                base = prefixes.get((account, anchor), [])
                prefixes[account, response["id"]] = [*base, *body["input"], *response["output"]]
            if self.step == "exhausted":
                self.reset = min(windows.values())
            return reply

    provider = AccountMeter()
    provider.unique_replies = True
    # Inline images need a session lease, but must never perform external I/O.
    monkeypatch.setattr(proxy, "lease_http_session", lambda: nullcontext(object()))
    transports = []

    async def direct(payload, headers, access_token, account_id, **kwargs):
        transports.append("http")
        _, events = provider.attempt(account_id, payload.model_dump(exclude_none=True), False)
        for event in events:
            yield "data: " + json.dumps(event) + "\n\n"

    monkeypatch.setattr(proxy, "core_stream_responses", direct)
    async with _client_reporting_committed_stream_failures(app_instance) as client:
        send = await make_bridge(client, app_instance, monkeypatch, provider)
        transcript = []

        async def remember(body):
            status, frames = await send(body)
            transcript[:] = body["input"]
            for frame in frames:
                if frame["type"] == "response.completed":
                    transcript.extend(frame["response"]["output"])
            return status, frames

        result = await measure(plan, provider, remember)
        if directory := os.getenv("LAB_ROUTE_REPORT"):
            (Path(directory) / f"{seed}.json").write_text(json.dumps(dict(seed=seed, initial=result, observed=[])))
        assert result["result"] == "passed", result
        assert not provider.unsafe
        await _import_account(client, "lab-c", "lab-c@example.com")
        ids = await install(pool, now)
        provider.expired.update(windows)
        provider.step = "retry"
        observations = []
        if scope == "fresh":
            transcript.clear()
        for i, kind in enumerate((*retries, "text")):
            if i == len(retries):
                now += 3601
                pool = advance(pool, "tick")
                provider.expired = {k for k, v in windows.items() if v > now}
            expected = predict(pool)
            provider.attempts.clear()
            transports.clear()
            content = [{"type": "input_text", "text": f"request {i}"}]
            if kind == "image":
                content.append(IMAGE)
            transcript.append({"role": "user", "content": content})
            status, frames = await send(
                {
                    "model": "gpt-5.4",
                    "stream": True,
                    "instructions": "",
                    "input": list(transcript),
                },
                thread="lab" if scope == "same" else "retry",
            )
            calls = [ids.index(a) for a, _, _ in provider.attempts]
            terminal = [f for f in frames if f["type"] in ("response.completed", "response.failed", "error")]
            observations.append(
                {
                    "input": kind,
                    "route": ("http" if transports else "bridge") if calls else "blocked",
                    "status": status,
                    "calls": calls,
                    "allowed": sorted(expected.allowed),
                    "reset": (terminal[0].get("error", {}).get("resets_at", now) - now) if terminal else None,
                    "expected_reset": expected.retry * 3600 if expected.retry else None,
                    "after_tick": i == len(retries),
                }
            )
            if directory := os.getenv("LAB_ROUTE_REPORT"):
                (Path(directory) / f"{seed}.json").write_text(
                    json.dumps(dict(seed=seed, initial=result, observed=observations))
                )
            assert len(terminal) == 1, (status, calls)
            if expected.allowed:
                assert len(calls) == 1 and calls[0] in expected.allowed, "incorrect_dispatch"
                assert status == 200 and terminal[0]["type"] == "response.completed"
                assert not provider.unsafe
                account, wire, _ = provider.attempts[0]
                anchor = wire.get("previous_response_id")
                if anchor:
                    assert (account, anchor) in prefixes, "unknown or foreign response"
                restored = [*prefixes.get((account, anchor), []), *wire["input"]]
                assert visible(restored) == visible(transcript), "changed replay"
                transcript.extend(terminal[0]["response"]["output"])
            else:
                assert calls == [], "dispatch_after_exhaustion"
                assert status == 429, "missing_quota_status"
                assert terminal[0]["error"]["code"] == "usage_limit_reached"
                assert expected.retry is not None
                assert terminal[0]["error"]["resets_at"] == now + expected.retry * 3600, "wrong_pool_deadline"


@pytest.mark.parametrize("name", bridge_paths())
async def test_model_dispatch(app_instance, monkeypatch, name):
    history, fault = name.split("-")
    path = bridge_paths()[name]
    end = replay(path)
    provider = Meter()
    async with _client_reporting_committed_stream_failures(app_instance) as client:
        send = await make_bridge(client, app_instance, monkeypatch, provider)
        plan = ({"text": "ok", "search": "web", "settled": "tool"}.get(history, history), fault)
        outcome = await measure(plan, provider, send)
        assert outcome["result"] == "passed" and not provider.unsafe, (path, outcome)
        owners = [account for account, _, _ in provider.attempts]
        assert len(owners) == 1 + int(end.phase == "sent"), path
        assert int(owners[0] != owners[-1]) == end.owner, path


@pytest.mark.parametrize("name", fence_paths())
async def test_session_fence(app_instance, monkeypatch, name):
    from app.dependencies import get_proxy_service_for_app
    from app.modules.proxy._service.http_bridge import quarantine as q

    path = fence_paths()[name]
    provider = Provider(int(time.time()) + 3600)
    sockets = []
    async with _client_reporting_committed_stream_failures(app_instance) as client:
        send = await make_bridge(client, app_instance, monkeypatch, provider, sockets=sockets)
        provider.step = "tool" if path[-1] == "pending" else "ok"
        body = {"model": "gpt-5.4", "instructions": "", "stream": True, "input": [{"role": "user", "content": "old"}]}
        assert (await send(body))[0] == 200
        owner = provider.owner
        service = get_proxy_service_for_app(app_instance)
        (session,) = service._http_bridge_sessions.values()
        for event in path[:-1]:
            if event == "silence":
                q._record_http_bridge_quarantine_eventless_timeout(service, session)
            else:
                q._quarantine_http_bridge_session(
                    service, session, reason=q._HTTP_BRIDGE_QUARANTINE_POISONED_ANCHOR_REASON
                )
        assert q._http_bridge_session_key_quarantined(service, session.key)
        assert q._http_bridge_session_key_poison_quarantined(service, session.key) == ("poison" in path)
        provider.step = "ok"
        provider.attempts.clear()
        history = [{"type": "compaction", "encrypted_content": "lab-summary"}]
        if path[-1] == "text":
            history = [{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "answer"}]
        if path[-1] == "missing":
            history = body["input"]
        body["input"] = [*history, {"role": "user", "content": "continue"}]
        status, frames = await send(body)
        if fresh_after_fence(path):
            assert status == 200 and frames[-1]["type"] == "response.completed", (path, status)
            ((target, wire, _),) = provider.attempts
            assert target == owner and len(sockets) == 2 and not wire.get("previous_response_id")
            assert len(wire["input"]) == len(body["input"])
            if path[-1] == "compact":
                assert wire["input"][0]["encrypted_content"] == "lab-summary"
        else:
            assert status == 404 and not provider.attempts, (path, status)


@pytest.mark.parametrize("name", owner_paths())
async def test_owner_admission(app_instance, monkeypatch, name):
    from app.dependencies import get_proxy_service_for_app

    history, session, owner, peer, identity = owner_paths()[name]
    now = int(time.time())
    provider = Provider(now + 3600, step="ok")
    async with _client_reporting_committed_stream_failures(app_instance) as client:
        send = await make_bridge(client, app_instance, monkeypatch, provider, echo_turn=identity == "token")
        body = {
            "model": "gpt-5.4",
            "instructions": "",
            "stream": True,
            "input": [{"role": "user", "content": "original"}],
        }
        status, frames = await send(body)
        assert status == 200 and frames[-1]["type"] == "response.completed"
        original = provider.attempts[0][0]
        if session == "cold":
            service = get_proxy_service_for_app(app_instance)
            async with service._http_bridge_lock:
                (previous,) = service._http_bridge_sessions.values()
                service._http_bridge_sessions.clear()
                service._http_bridge_turn_state_index.clear()
                service._http_bridge_previous_response_index.clear()
            await service._close_http_bridge_session(previous, release_durable_session=False)
        owner_index = 0 if original == "lab-a" else 1
        pool = (owner, peer) if owner_index == 0 else (peer, owner)
        expected = predict(pool)
        await install(pool, now)
        provider.attempts.clear()
        if history == "changed":
            body["input"][0]["content"] = "rewritten"
        prior = frames[-1]["response"]
        followup = {"role": "user", "content": "continue"}
        body["input"].extend([*prior["output"], followup])
        status, frames = await send(body)
        if owner_index in expected.allowed:
            assert status == 200 and frames[-1]["type"] == "response.completed"
            ((target, wire, _),) = provider.attempts
            assert target == original and wire["previous_response_id"] == prior["id"]
            assert wire["input"] == [followup], "completed output repeated or new input changed"
            return
        if expected.allowed and history == "exact":
            assert status == 200 and frames[-1]["type"] == "response.completed"
            ((target, wire, _),) = provider.attempts
            assert target != original and not wire.get("previous_response_id")
            assert visible(wire["input"]) == visible(body["input"])
            return
        assert not provider.attempts
        error = frames[0]["error"]
        if expected.retry is not None:
            assert status == 429 and error["code"] == "usage_limit_reached", (status, error["code"])
            assert error["resets_at"] == now + expected.retry * 3600
            assert error["type"] == "usage_limit_reached"
        else:
            assert status in (502, 503) and error["code"] != "usage_limit_reached", (status, error["code"])
            assert not error.get("resets_at")
