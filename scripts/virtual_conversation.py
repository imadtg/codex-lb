"""Finite conversation contract. No proxy imports, payloads, clocks or I/O."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, replace

from scripts.virtual_account import Member, Pool, Trace, advance, predict

# These are ordered inputs, not message contents. The client owns the continuation.
RESUMES = {
    "resume": ("request", "continue"),
    "resume_updated": ("update", "request", "continue"),
    "resume_interleaved": ("request", "update", "continue"),
}

# Each value represents the minimum material needed by the *next* request.
HISTORY = ("text", "reasoning", "compact", "search", "lite", "pending", "settled", "delta", "missing")
# Only a full history ending in an answer has this unanswered tail.
ANSWERED = ("text", "reasoning", "compact", "search", "lite")
BINDING = ("portable", "file", "turn", "session", "single")
TRANSPORT = ("http_bridge", "websocket", "http_stream")
WINDOW = ("ready", "short", "long", "paused")
POOL_EVENTS = ("tick", *(f"{i}/{event}" for i in range(2) for event in WINDOW))
PHASE = ("ready", "sent", "accepted", "visible", "refused", "stale", "lost", "expired", "uncertain", "stopped")


@dataclass(frozen=True, slots=True)
class Conversation:
    pool: Pool = (Member(), Member())
    owner: int = 0
    history: str = "text"
    binding: str = "portable"
    phase: str = "ready"
    image: bool = False
    switched: bool = False
    followup: str = ""

    @property
    def transferable(self) -> bool:
        return self.binding == "portable" and self.history not in ("pending", "missing")

    def actions(self) -> Trace:
        # A refresh can arrive between *any* two provider events.
        if self.phase == "ready":
            return (*POOL_EVENTS, *BINDING, *HISTORY, "toggle_image", "switch_model", "send")
        if self.phase == "sent":
            return (*POOL_EVENTS, "accept", "quota", "stale", "disconnect", "unfenced", "reject")
        if self.phase in ("accepted", "visible"):
            return (*POOL_EVENTS, "quota", "disconnect", "finish", "tool_call", "show")
        if self.phase == "waiting":
            return (*POOL_EVENTS, "new_request", *RESUMES)
        if self.phase == "stopped":
            return (*POOL_EVENTS, "new_request")
        if self.phase == "lost":
            return (*POOL_EVENTS, "reconnect", "timeout")
        return (*POOL_EVENTS, "reconnect", "stop")

    def step(self, event: str) -> Conversation:
        if event == "tick":
            return replace(self, pool=advance(self.pool, event))
        if "/" in event:
            index, label = event.split("/")
            member = Member() if label == "ready" else Member().change(label)
            return replace(self, pool=(self.pool[0], member) if index == "1" else (member, self.pool[1]))
        if event == "toggle_image":
            return replace(self, image=not self.image)
        if event == "switch_model":
            return replace(self, switched=not self.switched)
        if event in BINDING:
            return replace(self, binding=event)
        if event in HISTORY:
            return replace(self, history=event, followup="")
        if self.phase == "waiting":
            # Either a manual message or the scheduler can extend this turn.
            return replace(self, phase="ready", followup="resume" if event == "new_request" else event)
        if event in ("send", "reconnect"):
            eligible = predict(self.pool).allowed
            if event == "send" and self.owner in eligible:
                return replace(self, phase="sent")
            if self.may_move and 1 - self.owner in eligible:
                return replace(self, owner=1 - self.owner, phase="sent")
            return self.stop()
        if event == "quota":
            pool = (
                self.pool if self.pool[self.owner].credential == "paused" else advance(self.pool, f"{self.owner}/short")
            )
            return replace(self, pool=pool, phase="refused" if self.phase == "sent" else "stopped")
        if event == "disconnect":
            return replace(self, phase="lost" if self.phase == "sent" else "stopped")
        if event in ("tool_call", "finish"):
            return replace(self, phase="ready", history="pending" if event == "tool_call" else "text", followup="")
        if event == "stop":
            return self.stop()
        phase = {
            "new_request": "ready",
            "accept": "accepted",
            "show": "visible",
            "reject": "stopped",
            "timeout": "expired",
            "unfenced": "uncertain",
            "stale": "stale",
        }[event]
        return replace(self, phase=phase)

    def stop(self) -> Conversation:
        # Only pre-acceptance refusal creates a new unanswered request.
        # Bound this graph to one such request before the next reply.
        if self.phase == "refused" and self.history in ANSWERED and not self.followup:
            return replace(self, phase="waiting")
        return replace(self, phase="stopped")

    @property
    def may_move(self) -> bool:
        if not self.transferable:
            return False
        if self.phase == "lost":
            # Only a complete durable chain supports fenced, eventless reconnect.
            return self.history == "delta"
        return self.phase in ("ready", "refused", "stale")


def graph() -> Iterator[tuple[Conversation, Trace, str, Conversation]]:
    """Explore all legal events. First visit supplies a shortest replay witness."""
    start = Conversation()
    queue: deque[tuple[Conversation, Trace]] = deque([(start, ())])
    seen = {start}
    while queue:
        state, path = queue.popleft()
        for event in state.actions():
            dest = state.step(event)
            if dest not in seen:
                queue.append((dest, (*path, event)))
                seen.add(dest)
            yield state, path, event, dest


def replay(path: Trace) -> Conversation:
    state = Conversation()
    for event in path:
        if event not in state.actions():
            raise ValueError(event)
        state = state.step(event)
    return state


def bridge_paths() -> dict[str, Trace]:
    """Materialize legal model paths whose events the loopback provider can emit."""
    paths = {}
    for history in ("text", "settled", "lite", "compact", "search"):
        for fault, suffix in {
            "quota": ("quota", "reconnect"),
            "accepted": ("accept", "quota"),
            "visible": ("accept", "show", "quota"),
        }.items():
            start = ("send", "accept", "tool_call") if history == "settled" else ()
            paths[history + "-" + fault] = (*start, history, "send", *suffix)
    return paths


def fence_paths() -> dict[str, Trace]:
    return {
        f"{event}-{history}": (*(("silence", "silence") if event == "timeout" else ("poison",)), history)
        for event in ("timeout", "poison")
        for history in ("compact", "text", "pending", "missing")
    }


@dataclass(frozen=True, slots=True)
class Fence:
    """Independent remaining lifetimes, in seconds, for one session key."""

    strike: int = 0
    silent: int = 0
    poison: int = 0

    def step(self, action: str) -> Fence:
        if action == "silence":
            return Fence(600, 600 if self.strike else 0, self.poison)
        if action == "poison":
            return Fence(600 if self.strike else 0, self.silent, 600)
        if action == "complete":
            # Clearing a bad anchor leaves an independent socket fence in force.
            if self.poison and self.silent:
                return replace(self, poison=0)
            return Fence()
        elapsed = int(action)
        return Fence(*(max(0, t - elapsed) for t in (self.strike, self.silent, self.poison)))

    @property
    def blocked(self) -> bool:
        return bool(self.silent or self.poison)


def fresh_after_fence(events: Trace) -> bool:
    """Only a socket failure permits a fresh, independently complete history."""
    state = Fence()
    for event in events[:-1]:
        state = state.step(event)
    return state.blocked and not state.poison and events[-1] in ("compact", "text")
