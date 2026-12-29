"""Test the verifier without starting real clients or touching operator state."""

from collections import Counter
from copy import deepcopy
from itertools import islice

import pytest

from scripts import continuity_world as world
from scripts import overnight_continuity as nightly
from scripts.calibrate_clients import differences
from scripts.paired_continuity import compare, logical
from scripts.verify_continuity import ordered_cases, reuse_plan
from scripts.virtual_conversation import Conversation
from scripts.virtual_lifecycle import generated, paired_plans
from tests.integration.client_acceleration import ClientBatch

pytestmark = pytest.mark.unit


def test_generated_events_are_replayable_and_enabled():
    for seed in [1571866661, 1571868177, *range(80)]:
        environment = world.generate(seed)
        assert environment == world.generate(seed)
        state = Conversation()
        for event in environment.timeline:
            assert event in state.actions()
            state = state.step(event)
        for check in world.CHECKS:
            assert check(environment) is None, (seed, check.__name__)
    observations = world.audit(20, 200)
    assert not observations["violations"]
    for name in ("send", "reconnect", "quota", "tool_call", "disconnect", "show", "switch_model", "resume"):
        assert observations["coverage"]["event/" + name]


def test_latency_varies_independently_of_reopening_and_preserves_control_cost():
    plans = paired_plans(range(128))
    assert {(p.scheduled, p.latency) for p in plans.values()} == {
        (waiting, mode) for waiting in (False, True) for mode in ("prompt", "first", "last", "spread")
    }
    for p in plans.values():
        delays = [p.provider_delay(i + 1) for i in range(len(p.delays))]
        assert sum(delays) == pytest.approx(0 if p.latency == "prompt" else 2.5)
        if p.latency == "last":
            assert delays[-1] == 2.5
        if p.latency == "first":
            assert delays[0] == 2.5


def test_budget_keeps_unranked_controls_replays_and_explicit_fallback():
    def plan():
        return list(islice(nightly.diverse(10, 400, [2, 4, 6, 8], budgeted=True, previous=(2, 1, 3, 5)), 20))

    choices = plan()
    assert choices == plan()
    assert len({c.seed for c in choices}) == 20
    assert Counter(c.source for c in choices) == dict(coverage=10, disagreement=4, history=3, blind=3)
    assert [c.seed for c in choices if c.source == "disagreement"] == [2, 4, 6, 8]
    assert [c.seed for c in choices if c.source == "history"] == [1, 3, 5]
    assert all(c.seed > 409 for c in choices if c.source == "blind")
    assert all(c.predicted_seconds > 0 for c in choices)
    assert all(a.fours[0] <= b.fours[0] for a, b in zip(choices, choices[1:]))
    fallback = list(islice(nightly.diverse(10, 400, [], budgeted=True), 4))
    assert [c.source for c in fallback] == ["coverage", "disagreement-fallback", "blind", "history-fallback"]


def test_history_keeps_failures_separate_and_rejects_bad_seeds(tmp_path):
    path = tmp_path / "progress.json"
    nightly.write(path, dict(clients=[dict(seed=30, status="passed"), dict(seed=7, status="failed")]))
    assert nightly.historical(path, 0, 5) == ([7], (30,))
    nightly.write(path, dict(clients=[dict(seed=True)]))
    with pytest.raises(ValueError):
        nightly.historical(path, 0, 5)


def test_no_certification_for_wrong_branch_or_shared_failures():
    seeds = [16, 1571865892]
    cases = ordered_cases(seeds)
    assert cases == ["stock-control-16", "stock-generated-16", "stock-generated-1571865892", "stock-control-1571865892"]
    expected = reuse_plan(cases, seeds)
    assert [c for c in cases if expected[c]["branch"]] == [cases[1]]
    assert [c for c in cases if expected[c]["warm"]] == [cases[3]]
    cold: dict[str, dict] = {}
    for name, plan in paired_plans(seeds).items():
        outcome = logical(plan)
        cold[name] = dict(compare(plan, outcome, outcome), status="passed", client="passed")
    fast = deepcopy(cold)
    for name in cases:
        fast[name]["reuse"] = expected[name]

    def errors():
        return differences(seeds, cold, fast, reuse=True, clock=False)

    assert not errors()
    fast[cases[1]]["reuse"]["branch"] = False
    assert errors()
    fast[cases[1]]["reuse"]["branch"] = True
    fast[cases[1]]["driver"] = "native"
    assert errors()
    del fast[cases[1]]["driver"]
    for rows in (cold, fast):
        rows[cases[0]]["packaged"]["actions"] = 2
    assert errors()


def test_completed_prefix_only_when_stopped_and_clean(tmp_path):
    import sqlite3
    from contextlib import closing

    batch = ClientBatch(tmp_path)
    plan = generated(16)
    assert plan.restart == "before"
    assert batch.begin(plan) == (None, ())
    state = batch.home / "server/userdata"
    state.mkdir(parents=True)
    (state / "environment-id").write_text("lab")
    codex = batch.home / ".codex"
    (codex / "sessions").mkdir(parents=True)
    (codex / "sessions/rollout").write_text("synthetic")
    (codex / "auth.json").write_text("never copy")
    batch.requests = [()] * (1 + plan.warmups + int(plan.tool))
    with closing(sqlite3.connect(state / "statev2.sqlite", autocommit=True)) as db:
        db.execute("CREATE TABLE orchestration_v2_projection_runs(thread_id TEXT,payload_json TEXT)")
        db.executemany(
            "INSERT INTO orchestration_v2_projection_runs VALUES (?,?)",
            [("lab", '{"status":"running"}')] * (1 + plan.warmups),
        )
        with pytest.raises(AssertionError):
            batch.capture(plan, "lab")
        assert batch.prefix is None
        db.execute("""UPDATE orchestration_v2_projection_runs SET payload_json='{"status":"completed"}'""")
    batch.capture(plan, "lab")
    assert not (batch.store / ".codex/auth.json").exists()
    (codex / "sessions/rollout").write_text("changed")
    assert batch.begin(plan)[0] == "lab"
    assert (codex / "sessions/rollout").read_text() == "synthetic"
    assert batch.begin(generated(1571865892)) == (None, ())
    batch.failed = True
    with pytest.raises(AssertionError):
        batch.begin(plan)
    batch.close()


def test_layer_challenge_requires_actual_effect_and_clean_control():
    from scripts.challenge_clients import classify

    clean: dict[str, dict] = {"pair": dict(status="passed", client="passed", route=dict(actions=1))}
    altered = deepcopy(clean)
    checks = {"pair": "passed"}

    def score():
        return classify(clean, altered, checks, driver="native")

    assert score() == "unreached"
    altered["pair"].update(branch_reached=True)
    assert score() == "survived"
    altered["pair"].update(status="failed")
    assert score() == "incomplete"
    altered["pair"]["route"] = dict(actions=2)
    assert score() == "detected"
    clean["pair"].update(status="failed")
    assert score() == "invalid_control"


def test_cross_layer_campaign_keeps_failures_and_checks_blind_pairs(tmp_path, monkeypatch):
    import json

    folder = tmp_path / "trial"
    calls = []

    def batch(directory, seeds, *, reuse, offset, faketime):
        calls.append((directory.name, len(seeds), reuse, offset))
        for seed in seeds:
            nightly.write(directory / f"pair-{seed}.json", {})
        return [dict(seed=s, status="passed", comparison="equivalent") for s in seeds]

    def offline(module, *args):
        if module.endswith("paired_continuity"):
            nightly.write(folder / "simulation.json", dict(violations={}, schedules=110, distinct_shapes=81))
        elif module.endswith("continuity_world"):
            nightly.write(folder / "worlds.json", dict(worlds=110, violations={}))
        elif module.endswith("audit_equivalence"):
            assert "--churn" in args
            nightly.write(
                folder / "workload.json", dict(workload=dict(counts=dict(ticks=42), turns=300), history=dict(samples=3))
            )
        else:
            counts = dict(dispatch=524286, stop=1, quota=1, moves=1, continued=1, core=240, streams=1800)
            nightly.write(folder / "decisions.json", dict(violations={}, counts=counts))
        return 0

    monkeypatch.setenv("LAB_SERVER", "lab")
    monkeypatch.setattr(nightly, "client_version", lambda: "test")
    monkeypatch.setattr(nightly, "offline", offline)
    monkeypatch.setattr(nightly, "route_batch", lambda *a: dict(status="failed_or_incomplete", priority=[7000]))
    monkeypatch.setattr(nightly, "challenge", lambda *a: dict(status="passed"))
    monkeypatch.setattr(nightly, "routes", lambda *a: dict(status="passed"))
    monkeypatch.setattr(nightly, "paired_batch", batch)
    assert nightly.run(folder, 11, 120, 5, reuse=True, layered=True) == 1
    data = json.loads((folder / "progress.json").read_text())
    assert data["clients"][1]["seed"] == 7000
    assert data["clients"][2]["calibration"]["errors"] == ["incomplete"]
    assert data["completed_equivalent"] == 4
    assert ("trial", 1, False, 2) in calls and ("blind-accelerated", 1, True, 2) in calls


def test_environment_requires_every_observation_and_checks_controls(tmp_path):
    import json
    import xml.etree.ElementTree as ET

    from scripts import continuity_environment as lab

    base, varied = lab.schedules(0, 1)
    xml = tmp_path / "report.xml"
    suite = ET.Element("testsuite")
    for plan, result in ((base, "passed"), (varied, "stall")):
        case = ET.SubElement(suite, "testcase")
        props = ET.SubElement(case, "properties")
        ET.SubElement(props, "property", name="observation", value=json.dumps([plan.key(), result]))
        if result != "passed":
            ET.SubElement(case, "failure")
    ET.ElementTree(suite).write(xml)
    rows = lab.observations(xml, [base, varied], 1)
    assert lab.differences(rows) == [
        dict(seed=0, lane="resume", expected="completed", axes=["timing"], observed=["passed", "stall"])
    ]
    for plans, code in (([base, varied], 0), ([base], 1), ([base, base], 1)):
        with pytest.raises(ValueError):
            lab.observations(xml, plans, code)
    ET.SubElement(suite[0], "error")
    ET.ElementTree(suite).write(xml)
    with pytest.raises(ValueError):
        lab.observations(xml, [base, varied], 1)
    assert lab.classify(base, "completed", actions=2, expected_actions=1) == "actions"
    assert lab.classify(base, "completed", retained=False) == "history"
    closed = list(lab.experiment(1))
    assert any(p.pinned and p.expected == "quota" for p in closed)
    for p in closed:
        if p.expected == "quota":
            assert lab.classify(p, "quota", reset=200, expected_reset=100) == "wrong_reset"
        else:
            assert lab.classify(p, "quota") == "unexpected_quota"


def test_environment_replays_only_verified_reductions(tmp_path, monkeypatch):
    from dataclasses import asdict

    from scripts import continuity_environment as lab

    original = list(lab.schedules(0, 1))[1]
    visited = set()

    def replay(folder, plans, seconds):
        visited.update(plans)
        return {p: "stall" if p.timing == "poll" else "history" for p in plans}

    monkeypatch.setattr(lab, "replay", replay)
    findings = dict(violations=[dict(plan=asdict(original), verdict="stall")])
    report = lab.refine(tmp_path, findings, lab.time.monotonic() + 60)
    reduced = lab.Schedule(**report["results"][0]["reduced"])
    assert reduced in visited and reduced.timing == "poll" and reduced.width == 2
    assert reduced.history == "text" and reduced.turns == 1
    assert lab.refine(tmp_path, findings, 0)["status"] == "incomplete"
    assert lab.campaign(tmp_path, 0, 0)["status"] == "failed_or_incomplete"


def test_environment_exploration_has_independent_controls():
    from scripts import continuity_environment as lab

    plans = [p for seed in range(100) for p in lab.experiment(seed)]
    assert len(set(plans)) == len(plans)
    assert {p.width for p in plans} == set(range(1, 9))
    assert {p.weekly for p in plans if p.lane == "closed" and p.pinned} == {True, False}
    assert {p.timing for p in plans if p.history == "results"} == {"serial", "poll"}
    assert {generated(i).refresh_during_quota for i in range(100) if generated(i).scheduled} == {True, False}


def test_environment_campaign_replays_disagreements_and_marks_partial_batches(tmp_path, monkeypatch):
    import json
    import subprocess

    from scripts import continuity_environment as lab

    batches = []

    def replay(directory, plans, seconds):
        batches.append(plans)
        if len(batches) > 1:
            raise subprocess.TimeoutExpired("pytest", seconds)
        return {p: "stall" if p.timing == "overlap" else "passed" for p in plans}

    monkeypatch.setattr(lab, "replay", replay)
    report = lab.campaign(tmp_path, 20, lab.time.monotonic() + 300, count=1, prior=(3,))
    assert report["status"] == "failed_or_incomplete"
    assert report["priority"] == [3] and report["executed"] == 2
    assert batches[1][0].seed == 20
    assert json.loads((tmp_path / "environment.json").read_text()) == report
    assert nightly.environment_history(tmp_path / "progress.json") == (3,)
