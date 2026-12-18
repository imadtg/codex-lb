"""Short-lived deadlines for native HTTP failures, scoped to one client and turn."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from threading import Lock
from uuid import UUID

from app.core.clock import REAL_CLOCK, Clock

CLIENT_HEADER = "x-codex-lb-reset-client"
THREAD_HEADER = "x-codex-lb-reset-thread"
TURN_HEADER = "x-codex-lb-reset-turn"
_TTL = 60
_CAPACITY = 2048
type Scope = tuple[str, UUID, UUID, UUID]


def scope(key: str, client: str, thread: str, turn: str) -> Scope | None:
    try:
        return key, UUID(client), UUID(thread), UUID(turn)
    except ValueError:
        return None


@dataclass(slots=True)
class TurnReset:
    clock: Clock
    deadline: int | None = None
    expires: float = 0

    def record(self, reset: int) -> None:
        if reset > self.clock.time():
            with _lock:
                self.expires = self.clock.monotonic() + _TTL
                self.deadline = reset


# Readers and writers can belong to different ASGI threads. Replacement on start
# means a superseded stream can only update its own detached receipt.
_receipts: OrderedDict[Scope, TurnReset] = OrderedDict()
_lock = Lock()


def subscribe(key: str, client: str, metadata: Mapping[str, object], *, clock: Clock = REAL_CLOCK) -> TurnReset | None:
    thread = metadata.get("thread_id")
    turn = metadata.get("turn_id")
    if not isinstance(thread, str) or not isinstance(turn, str):
        return None
    identity = scope(key, client, thread, turn)
    if identity is None:
        return None
    receipt = TurnReset(clock)
    with _lock:
        _receipts[identity] = receipt
        _receipts.move_to_end(identity)
        if len(_receipts) > _CAPACITY:
            _receipts.popitem(last=False)
    return receipt


def read(key: str, headers: Mapping[str, str]) -> int | None:
    identity = scope(key, headers.get(CLIENT_HEADER, ""), headers.get(THREAD_HEADER, ""), headers.get(TURN_HEADER, ""))
    if identity is None:
        return None
    with _lock:
        receipt = _receipts.get(identity)
        if (
            receipt
            and receipt.expires > receipt.clock.monotonic()
            and receipt.deadline
            and receipt.deadline > receipt.clock.time()
        ):
            return receipt.deadline
    return None
