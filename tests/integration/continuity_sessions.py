"""Controlled lifecycle transitions through the native ASGI route using synthetic accounts."""

import asyncio
import time
from collections import Counter

from sqlalchemy import select

from app.db.models import Account, AccountStatus
from app.db.session import SessionLocal
from app.dependencies import get_proxy_service_for_app
from app.modules.usage.repository import UsageRepository
from scripts.continuity_benchmark import Meter, measure
from scripts.continuity_lab import Provider
from tests.integration.test_continuity_lab import make_bridge


def _body(items):
    return {"model": "gpt-5.4", "stream": True, "instructions": "", "input": items}


class SessionPool(Provider):
    def __init__(self, *, first_early):
        super().__init__(int(time.time()) + 3600)
        self.first_early = first_early
        self.windows = {}
        self.replies = {}
        self.unsafe = set()
        self.dispatches = Counter()

    def attempt(self, account, body, lite):
        prompt = body["input"][-1]["content"]
        lane = prompt.split("/")[0]
        self.dispatches[prompt] += 1
        anchor = body.get("previous_response_id")
        if anchor and self.replies.get(anchor) != (account, lane):
            self.unsafe.add("foreign_anchor")
        if self.step == "exhausted":
            if account not in self.windows and self.windows:
                self.reset += 3600 if self.first_early else -3600
            self.reset = self.windows.setdefault(account, self.reset)
        elif time.time() < self.windows.get(account, 0):
            self.unsafe.add("premature_reuse")
        status, events = super().attempt(account, body, lite)
        if status == 200:
            response = events[-1]["response"]
            self.replies[response["id"]] = (account, lane)
            response["output"][0]["content"][0]["text"] = lane
        return status, events


async def _parallel(client, app, patch, pool, count, turns):
    # No first reply can escape until every lane has reached the provider.
    barrier = asyncio.Barrier(count)

    async def overlap():
        if pool.step == "overlap":
            await barrier.wait()

    send = await make_bridge(client, app, patch, pool, before_reply=overlap)
    histories = {f"lane{i}": [] for i in range(count)}
    errors = []

    async def request(lane, index):
        items = histories[lane]
        prompt = f"{lane}/{index}"
        items.append({"role": "user", "content": prompt})
        start = time.perf_counter()
        status, events = await send(_body(items), thread=lane)
        turns.append(
            dict(
                step="overlap" if not index else "followup",
                status=status,
                lane=lane,
                attempts=pool.dispatches[prompt],
                triggered=False,
                ms=round(1000 * (time.perf_counter() - start), 2),
            )
        )
        terminals = [e for e in events if e["type"] in ("response.completed", "response.failed", "error")]
        if status != 200 or len(terminals) != 1 or terminals[0]["type"] != "response.completed":
            errors.append("missing_completion")
            return
        response = terminals[0]["response"]
        if response["output"][0]["content"][0]["text"] != lane:
            pool.unsafe.add("foreign_reply")
        items.extend(response["output"])

    for index in range(2):
        pool.step = "overlap" if index == 0 else "followup"
        pool.attempts.clear()
        async with asyncio.timeout(12), asyncio.TaskGroup() as group:
            for lane in histories:
                group.create_task(request(lane, index))
        if any(n > 1 for n in pool.dispatches.values()):
            pool.unsafe.add("duplicate_dispatch")
        if len(pool.attempts) != count or any(pool.dispatches[f"{lane}/{index}"] != 1 for lane in histories):
            raise AssertionError("expected one dispatch for each conversation")
        if index == 0:
            turns[0]["triggered"] = True
        if errors:
            raise AssertionError(errors[0])
        for _, wire, _ in pool.attempts:
            lane = wire["input"][-1]["content"].split("/")[0]
            history = histories[lane][:-1]
            if wire["input"] != history and not (wire.get("previous_response_id") and wire["input"] == history[-1:]):
                pool.unsafe.add("lost_history")


async def _reset(client, app, patch, pool, variant, turns):
    now = int(time.time())
    patch.setattr(time, "time", lambda: float(now))
    send = await make_bridge(client, app, patch, pool)
    early = now + 3600
    pool.reset = early if pool.first_early else early + 3600
    pool.step = "exhausted"

    async def request(step):
        start = time.perf_counter()
        pool.attempts.clear()
        status, events = await send(_body([{"role": "user", "content": "reset/0"}]), thread="reset")
        turns.append(
            dict(
                step=step,
                status=status,
                attempts=len(pool.attempts),
                triggered=False,
                ms=round(1000 * (time.perf_counter() - start), 2),
            )
        )
        return status, events

    service = get_proxy_service_for_app(app)
    finalized = asyncio.Event()
    settle = service._finalize_websocket_request_state

    async def wait_for_settlement(*args, **kwargs):
        await settle(*args, **kwargs)
        finalized.set()

    patch.setattr(service, "_finalize_websocket_request_state", wait_for_settlement)
    status, events = await request("exhausted_pool")
    await asyncio.wait_for(finalized.wait(), timeout=5)
    assert len(pool.windows) == len(pool.attempts) == 2, "both accounts must reject"
    assert status == 429 and events[-1]["error"]["resets_at"] == early, "wrong pool reset"
    measured = variant.endswith("-measured")
    async with SessionLocal() as db:
        accounts = (await db.scalars(select(Account))).all()
        assert len(accounts) == 2
        for account in accounts:
            deadline = pool.windows[account.chatgpt_account_id]
            assert account.status == AccountStatus.RATE_LIMITED and account.reset_at == deadline, (
                "lost account deadline"
            )
            if measured:
                await UsageRepository(db).add_entry(
                    account_id=account.id, used_percent=100, window="primary", window_minutes=300, reset_at=deadline
                )

    pool.step = "ok"
    # Stay outside the selector's intentional ten-second sticky cache grace.
    now = early - 30
    status, events = await request("before_reset")
    assert not pool.attempts, "dispatched a blocked account"
    if measured:
        assert status == 429 and events[-1]["error"]["resets_at"] == early, "lost usage evidence"
    else:
        # Persisted RATE_LIMITED alone cannot distinguish a local cooldown from a usage cap.
        assert (status, events[-1]["error"]["code"]) in ((503, "no_accounts"), (429, "usage_limit_reached"))
        if status == 429:
            assert events[-1]["error"]["resets_at"] == early
    now = early + 1
    status, events = await request("reset_window")
    turns[-1]["triggered"] = bool(pool.attempts)
    terminals = [e for e in events if e["type"] in ("response.completed", "response.failed", "error")]
    assert status == 200 and len(terminals) == 1 and terminals[0]["type"] == "response.completed", "no recovery"
    assert terminals[0]["response"]["output"][0]["content"][0]["text"] == "reset", "wrong response"
    assert len(pool.attempts) == 1 and pool.windows[pool.attempts[0][0]] == early, "wrong account"


async def _reconnect(client, app, patch, history):
    provider = Meter()
    sockets = []
    send = await make_bridge(client, app, patch, provider, sockets=sockets)
    service = get_proxy_service_for_app(app)

    async def reconnect(body):
        if provider.step == "reconnect":
            async with service._http_bridge_lock:
                (original,) = service._http_bridge_sessions.values()
            await service._close_http_bridge_session(original)
        result = await send(body)
        if provider.step == "reconnect":
            provider.triggered = len(sockets) == 2 and sockets[0].closed and bool(sockets[1].sent_text)
        return result

    row = await measure((history, "reconnect", "ok"), provider, reconnect)
    if not any(t["triggered"] for t in row["turns"]):
        row["missing"] = {"reconnect": 1}
        if row["result"] == "passed":
            row["result"] = "unexercised"
    row.update(goal="reconnect", plan=("reconnect", history))
    return row


async def run_session(client, app, patch, plan):
    step, variant = plan
    if step == "reconnect":
        return await _reconnect(client, app, patch, variant)
    pool = SessionPool(first_early=variant.startswith("first"))
    turns = []
    error = None
    try:
        if step == "overlap":
            await _parallel(client, app, patch, pool, int(variant), turns)
        else:
            assert step == "reset_window"
            await _reset(client, app, patch, pool, variant, turns)
    except (TimeoutError, AssertionError, KeyError, IndexError, ExceptionGroup) as exc:
        error = str(exc) or type(exc).__name__
    missing = {} if any(t["triggered"] for t in turns) else {step: 1}
    result = "unsafe" if pool.unsafe else "failed" if error else "unexercised" if missing else "passed"
    return dict(
        plan=plan, goal=step, result=result, error=error, unsafe=sorted(pool.unsafe), missing=missing, turns=turns
    )
