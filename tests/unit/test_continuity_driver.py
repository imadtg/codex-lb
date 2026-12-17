"""Fault injection must expose a broken proxy, even when it returns success."""

import copy

import pytest

from scripts.continuity_lab import CASES, Provider, play

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("case", "fault"),
    [
        ("accepted", "duplicate"),
        ("handoff", "anchor"),
        ("compaction", "drop"),
        ("catalog", "marker"),
        ("visible", "repeat"),
        ("exhausted", "reset"),
    ],
)
async def test_lab_detects_broken_adapters(case, fault):
    provider = Provider(2000000000)

    async def send(body):
        wire = copy.deepcopy(body)
        lite = provider.step == "lite"
        if provider.step == "standard":
            wire["input"] = wire["input"][1:]
            lite = fault == "marker"
        reply = provider.attempt("a", wire, lite)
        if provider.step in ("quota", "exhausted"):
            replacement = copy.deepcopy(wire)
            if fault == "anchor":
                replacement["previous_response_id"] = "foreign"
            if fault == "drop":
                replacement["input"].pop(0)
            reply = provider.attempt("b", replacement, lite)
            if fault == "reset":
                reply[1][0]["error"]["resets_at"] += 1
        if provider.step == "accepted":
            provider.attempt("b", wire, lite)
        if provider.step == "visible":
            reply[1].insert(1, reply[1][1])
        return reply

    with pytest.raises(AssertionError):
        await play(CASES[case], provider, send)
