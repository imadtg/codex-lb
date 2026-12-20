"""Executable pooled-account contract. Deliberately independent of the proxy and storage."""

from __future__ import annotations

import random
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace

# Remaining logical ticks. A window with no corroborating measurement blocks
# dispatch but cannot authorize a subscription reset.
CREDENTIALS = ("valid", "warning", "expired", "revoked", "paused", "removed")
WINDOWS = {
    "clear": (0, 0),
    "short": (1, 0),
    "long": (2, 0),
    "weekly": (0, 2),
    "both": (1, 2),
    "unmeasured": (2, 0),
}
CHANGES = (*CREDENTIALS, *WINDOWS, "refresh", "cooldown")


@dataclass(frozen=True, slots=True)
class Member:
    credential: str = "valid"
    primary: int = 0
    secondary: int = 0
    measured: bool = True
    cooling: bool = False

    def change(self, event: str) -> Member:
        if event in CREDENTIALS:
            return replace(self, credential=event)
        if event in WINDOWS:
            p, s = WINDOWS[event]
            return replace(self, primary=p, secondary=s, measured=event != "unmeasured")
        if event == "cooldown":
            return replace(self, cooling=True)
        if event == "refresh":
            return replace(self, measured=True)
        if event != "tick":
            raise ValueError(event)
        return Member(
            "expired" if self.credential == "warning" else self.credential,
            max(0, self.primary - 1),
            max(0, self.secondary - 1),
            self.measured or self.primary <= 1,
        )


Pool = tuple[Member, ...]
Trace = tuple[str, ...]


@dataclass(frozen=True)
class Expectation:
    allowed: frozenset[int]
    retry: int | None


def predict(pool: Pool) -> Expectation:
    """Find the first tick with capacity by simulating window release."""
    usable = {i: m for i, m in enumerate(pool) if m.credential in ("valid", "warning")}
    ready = frozenset(i for i, m in usable.items() if not (m.primary or m.secondary or m.cooling))
    if not usable or any(not m.measured or not (m.primary or m.secondary) for m in usable.values()):
        return Expectation(ready, None)
    for tick in (1, 2):
        if any(m.primary <= tick and m.secondary <= tick for m in usable.values()):
            return Expectation(ready, tick)
    raise ValueError("window outside the finite domain")


def alphabet(size: int) -> Trace:
    return ("request", "tick", *(f"{i}/{event}" for i in range(size) for event in CHANGES))


def advance(pool: Pool, action: str) -> Pool:
    if action == "request":
        return pool
    if action == "tick":
        return tuple(m.change(action) for m in pool)
    index, event = action.split("/")
    i = int(index)
    return (*pool[:i], pool[i].change(event), *pool[i + 1 :])


def graph() -> Iterator[tuple[Pool, Trace, str, Pool]]:
    """Breadth-first traversal with a shortest witness to each source."""
    start = (Member(), Member())
    queue: deque[tuple[Pool, Trace]] = deque([(start, ())])
    visited: set[Pool] = {start}
    actions = alphabet(len(start))
    while queue:
        source, path = queue.popleft()
        for action in actions:
            target = advance(source, action)
            if target not in visited:
                visited.add(target)
                queue.append((target, (*path, action)))
            yield source, path, action, target


def generate(seed: int, size: int, length: int) -> Trace:
    rng = random.Random(seed)
    actions = alphabet(size)
    return tuple(rng.choice((*actions, *("tick", "request") * size)) for _ in range(length))


def shrink(trace: Trace, reproduces: Callable[[Trace], bool]) -> Trace:
    """Delete chunks, then single operations, preserving the same violation."""
    width = len(trace) // 2
    while width:
        for start in range(len(trace) - width + 1):
            shorter = trace[:start] + trace[start + width :]
            if reproduces(shorter):
                trace = shorter
                break
        else:
            width //= 2
    return trace
