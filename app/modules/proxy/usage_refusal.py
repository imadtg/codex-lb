"""Request-local evidence from subscription refusals, independent of replay permission."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from app.core.balancer.logic import upstream_reset_deadline
from app.core.balancer.types import UpstreamError
from app.core.clients.proxy import ProxyResponseError
from app.core.errors import OpenAIErrorEnvelope, openai_error
from app.modules.proxy.helpers import (
    _normalize_error_code,
    _parse_openai_error,
    _upstream_error_from_openai,
    is_upstream_usage_limit_rejection,
)
from app.modules.proxy.selection_errors import USAGE_LIMIT_REACHED

QUOTA_ATTEMPT_CEILING = 64

if TYPE_CHECKING:
    from app.core.openai.models import OpenAIError
    from app.modules.proxy.load_balancer import AccountSelection


@dataclass(frozen=True, slots=True)
class UsageRefusal:
    """One account's blocking deadline, or the earliest return across distinct attempts."""

    resets_at: int | None

    @classmethod
    def from_upstream(cls, code: str, error: UpstreamError, *, now: float) -> UsageRefusal | None:
        if not is_upstream_usage_limit_rejection(error_code=code, message=error.get("message")):
            return None
        reset = upstream_reset_deadline(error, now=now)
        return cls(math.ceil(reset) if reset is not None else None)

    @classmethod
    def from_openai(cls, error: OpenAIError, *, now: float) -> UsageRefusal | None:
        return cls.from_upstream(
            _normalize_error_code(error.code, error.type), _upstream_error_from_openai(error), now=now
        )

    def earliest(self, other: UsageRefusal | None) -> UsageRefusal:
        if other is None or other.resets_at is None:
            return self
        if self.resets_at is None or other.resets_at < self.resets_at:
            return other
        return self

    def after_selection(self, selection: AccountSelection) -> AccountSelection:
        """Only a spent search may fall back to a prior refusal. Preserve local denials."""
        if selection.account is not None or selection.error_code not in (None, "no_accounts", USAGE_LIMIT_REACHED):
            return selection
        return replace(
            selection,
            error_code=USAGE_LIMIT_REACHED,
            error_message="Usage limit reached",
            resets_at=self.earliest(UsageRefusal(selection.resets_at)).resets_at,
        )

    def envelope(self) -> OpenAIErrorEnvelope:
        return openai_error(USAGE_LIMIT_REACHED, "Usage limit reached", USAGE_LIMIT_REACHED, resets_at=self.resets_at)

    def after_bridge_failure(self, exc: ProxyResponseError, *, now: float) -> ProxyResponseError:
        error = _parse_openai_error(exc.payload)
        if error is None:
            return exc
        if exc.status_code == 503 and error.code == "no_accounts":
            return ProxyResponseError(429, self.envelope())
        if exc.status_code == 429 and (current := self.from_openai(error, now=now)) is not None:
            return ProxyResponseError(429, self.earliest(current).envelope())
        return exc
