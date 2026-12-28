"""One content-free record per Responses incident. Ordinals never span turns."""

from __future__ import annotations

import json
import logging
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, NamedTuple

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.clock import REAL_CLOCK, Clock

if TYPE_CHECKING:
    from app.core.balancer.logic import AccountState

logger = logging.getLogger("app.modules.proxy.continuity")
_current: ContextVar[QuotaTrace | None] = ContextVar("quota_trace", default=None)
MAX_ROWS = 128
MAX_EVENTS = 136
MARKER = "continuity_quota version=3 "


class Candidate(NamedTuple):
    member: int
    status: str
    primary: int | None
    secondary: int | None
    constraint: str


def _constraint(state: AccountState, now: float) -> str:
    if state.blocks_routing or (
        state.status.value == "reauth_required"
        and state.access_token_expires_at is not None
        and state.access_token_expires_at <= now
    ):
        return "credential"
    if state.ignore_standard_quota or state.limit_scoped_usage:
        return "scoped_usage"
    if state.usage_limit_state.blocks_account_use:
        return "account_limit"
    if state.routing_policy != "normal":
        return "policy"
    if (state.cooldown_until or 0) > now:
        return "cooldown"
    if state.health_tier or state.error_count:
        return "health"
    return "none"


# Never pass through provider strings, even when supplied in the code field.
_ERROR_CODES = frozenset(
    {
        "previous_response_owner_unavailable",
        "no_accounts",
        "bridge_continuity_persistence_failed",
        "upstream_unavailable",
        "upstream_operation_status_unknown",
        "payload_too_large",
        "stream_incomplete",
        "audio_too_large",
        "account_stream_cap",
        "continuity_owner_policy_conflict",
        "invalid_request_error",
        "server_is_overloaded",
        "previous_response_not_found",
    }
)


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
    clock: Clock = field(default_factory=lambda: REAL_CLOCK, kw_only=True, repr=False)
    _members: dict[str, int] = field(default_factory=dict, repr=False)
    _events: list[tuple[object, ...]] = field(default_factory=list)
    _rows: int = 0
    _failure: str | None = None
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

    def exclude(
        self, account_id: str, *, reason: Literal["request", "quarantine", "capacity_filter", "account_limit"]
    ) -> None:
        if reason not in ("request", "quarantine", "capacity_filter", "account_limit"):
            self._partial = True
            return
        if not self._closed:
            self._append("exclude", self._member(account_id), reason)

    def pool(self, states: Sequence[AccountState], *, restricted: bool, now: float, proof: bool = False) -> None:
        if self._closed:
            return
        if self._rows + len(states) > MAX_ROWS:
            self._partial = True
            return
        rows = []
        for state in states:
            # Use measured subscription usage, before any runtime pressure adjustment.
            primary = state.priority_used_percent
            secondary = state.priority_secondary_used_percent
            rows.append(
                Candidate(
                    self._member(state.account_id),
                    state.status.value,
                    _window(primary if primary is not None else state.used_percent, state.primary_reset_at, now),
                    _window(
                        secondary if secondary is not None else state.secondary_used_percent,
                        state.secondary_reset_at,
                        now,
                    ),
                    _constraint(state, now),
                )
            )
        self._rows += len(rows)
        self._append("proof" if proof else "pool", restricted, rows)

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
        self._failure = None
        error = nested.get("error")
        if isinstance(error, dict) and (
            error.get("code") == "usage_limit_reached" or error.get("type") == "usage_limit_reached"
        ):
            self._terminal = ("quota", _deadline(error.get("resets_at")))
        elif payload.get("type") == "response.completed" or nested.get("status") == "completed":
            self._terminal = ("completed", None)
        else:
            self._terminal = ("other", None)
            code = error.get("code") if isinstance(error, dict) else None
            self._failure = code if isinstance(code, str) and code in _ERROR_CODES else "unclassified"

    def finish(self, *, delivered: bool = True) -> None:
        if self._closed:
            return
        try:
            if not self._events or (
                self._terminal == ("completed", None) and sum(e[0] != "exclude" for e in self._events) <= 2
            ):
                return
            record = dict(
                surface=self.surface,
                at=int(self.clock.time()),
                partial=self._partial,
                failure=self._failure if delivered else None,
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


def capture_pool(
    states: Sequence[AccountState],
    *,
    restricted: bool,
    now: float,
    before_caps: Sequence[AccountState] = (),
    proof: bool = False,
) -> None:
    trace = current()
    if trace is not None:
        try:
            if len(before_caps) > len(states):
                retained = {s.account_id for s in states}
                for candidate in before_caps:
                    if candidate.account_id not in retained:
                        trace.exclude(
                            candidate.account_id,
                            reason="account_limit"
                            if candidate.usage_limit_state.blocks_account_use
                            else "capacity_filter",
                        )
            trace.pool(states, restricted=restricted, now=now, proof=proof)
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
