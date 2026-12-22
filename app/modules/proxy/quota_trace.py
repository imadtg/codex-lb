"""One content-free record per Responses incident. Ordinals never span turns."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, NamedTuple

from starlette.types import ASGIApp, Message, Receive, Scope, Send

if TYPE_CHECKING:
    from app.core.balancer.logic import AccountState

logger = logging.getLogger("app.modules.proxy.continuity")
_current: ContextVar[QuotaTrace | None] = ContextVar("quota_trace", default=None)
MAX_ROWS = 128
MAX_EVENTS = 136
MARKER = "continuity_quota version=2 "


class Candidate(NamedTuple):
    member: int
    status: str
    primary: int | None
    secondary: int | None
    constrained: bool


def _window(used: float | None, reset: int | None, now: float) -> int | None:
    if used is None:
        return None
    if used < 100:
        return 0
    return reset if type(reset) is int and now < reset < 2**40 else -1


def _deadline(value: object) -> int | None:
    return value if type(value) is int and 0 < value < 2**40 else None


@dataclass(slots=True)
class QuotaTrace:
    surface: str
    _members: dict[str, int] = field(default_factory=dict, repr=False)
    _events: list[tuple[object, ...]] = field(default_factory=list)
    _rows: int = 0
    _partial: bool = False
    _closed: bool = False
    _terminal: tuple[str, int | None] | None = None

    def suppress(self) -> None:
        self._closed = True
        self._members.clear()
        self._events.clear()

    def _member(self, account_id: str) -> int:
        if len(self._members) >= MAX_ROWS and account_id not in self._members:
            self._partial = True
            return -1
        return self._members.setdefault(account_id, len(self._members))

    def _append(self, *event: object) -> None:
        if len(self._events) < MAX_EVENTS:
            self._events.append(event)
        else:
            self._partial = True

    def pool(self, states: Sequence[AccountState], *, restricted: bool, now: float) -> None:
        if self._closed:
            return
        if self._rows + len(states) > MAX_ROWS:
            self._partial = True
            return
        rows = []
        for state in states:
            constrained = bool(
                state.blocks_routing
                or state.ignore_standard_quota
                or state.limit_scoped_usage
                or state.priority_used_percent is not None
                or state.priority_secondary_used_percent is not None
                or state.health_tier
                or state.error_count
                or (state.cooldown_until or 0) > now
                or state.routing_policy != "normal"
            )
            rows.append(
                Candidate(
                    self._member(state.account_id),
                    state.status.value,
                    _window(state.used_percent, state.primary_reset_at, now),
                    _window(state.secondary_used_percent, state.secondary_reset_at, now),
                    constrained,
                )
            )
        self._rows += len(rows)
        self._append("pool", restricted, rows)

    def choice(self, account_id: str | None, resets_at: int | None = None) -> None:
        if not self._closed:
            self._append("choice", self._member(account_id) if account_id is not None else None, _deadline(resets_at))

    def refused(self, account_id: str, deadline: int | None) -> None:
        if not self._closed:
            self._append("refusal", self._member(account_id), _deadline(deadline))

    def terminal(self, payload: object) -> None:
        if self._closed or not isinstance(payload, dict):
            return
        nested = payload.get("response", payload)
        if not isinstance(nested, dict):
            return
        error = nested.get("error")
        if isinstance(error, dict) and (
            error.get("code") == "usage_limit_reached" or error.get("type") == "usage_limit_reached"
        ):
            self._terminal = ("quota", _deadline(error.get("resets_at")))
        elif payload.get("type") == "response.completed" or nested.get("status") == "completed":
            self._terminal = ("completed", None)
        else:
            self._terminal = ("other", None)

    def finish(self, *, delivered: bool = True) -> None:
        if self._closed:
            return
        try:
            if not self._events or (self._terminal == ("completed", None) and len(self._events) <= 2):
                return
            record = dict(
                surface=self.surface,
                at=int(time.time()),
                partial=self._partial,
                events=self._events,
                terminal=self._terminal if delivered else None,
            )
            logger.info(MARKER + "%s", json.dumps(record, separators=(",", ":")))
        except Exception:
            # Diagnostics must never interfere with finalization.
            pass
        finally:
            self.suppress()


def current() -> QuotaTrace | None:
    return _current.get()


@contextmanager
def bind(trace: QuotaTrace | None) -> Generator[None]:
    token = _current.set(trace)
    try:
        yield
    finally:
        _current.reset(token)


def capture_pool(states: Sequence[AccountState], *, restricted: bool, now: float) -> None:
    trace = current()
    if trace is not None:
        try:
            trace.pool(states, restricted=restricted, now=now)
        except (ValueError, TypeError, AttributeError, ArithmeticError):
            trace.suppress()


class QuotaTraceMiddleware:
    """Observe final HTTP delivery. The stream normalizer supplies typed SSE terminals."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["path"].rstrip("/") not in ("/backend-api/codex/responses", "/v1/responses")
            or not logger.isEnabledFor(logging.INFO)
        ):
            await self.app(scope, receive, send)
            return
        trace = QuotaTrace("http")
        delivered = False

        async def observe(message: Message) -> None:
            nonlocal delivered
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                delivered = True
                body = message.get("body", b"")
                if isinstance(body, bytes) and len(body) <= 16384 and body.startswith(b"{"):
                    try:
                        trace.terminal(json.loads(body))
                    except (ValueError, RecursionError):
                        pass

        with bind(trace):
            try:
                await self.app(scope, receive, observe)
            finally:
                trace.finish(delivered=delivered)
