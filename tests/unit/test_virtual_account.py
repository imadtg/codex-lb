"""Property checks for the oracle, the production adapter and evidence gates."""

import json
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from scripts import audit_provider
from scripts.audit_virtual_account import LOGIC, MUTATIONS, ROOT, mutate
from scripts.check_virtual_account import Adapter, audit, replay
from scripts.virtual_account import Member, advance, alphabet, predict, shrink

pytestmark = pytest.mark.unit


def test_entire_two_member_graph():
    result = audit(10, 30)
    assert result["states"] == (6 * 8 * 2) ** 2
    assert result["edges"] == result["states"] * 30
    assert not result["missing"] and not result["violations"], result["violations"]
    assert set(result["outcomes"]) == {"dispatch", "quota", "stop"}


@settings(max_examples=150, derandomize=True, deadline=None)
@given(
    st.lists(st.sampled_from(alphabet(5)), min_size=1, max_size=80),
    st.lists(st.sampled_from(("paused", "expired", "revoked", "removed")), max_size=12),
)
def test_disabled_members_never_change_service(trace, disabled):
    assert replay(5, tuple(trace)) is None
    pool = (Member(),) * 5
    for event in trace:
        pool = advance(pool, event)
    with_noise = pool + tuple(Member(name) for name in disabled)
    assert predict(pool) == predict(with_noise)
    before = Adapter(pool).step(pool, "request")
    after = Adapter(with_noise).step(with_noise, "request")
    assert before == after and after[1] is None


def test_reducer_removes_noise_and_preserves_order():
    trace = ("tick", "0/short", "request", "1/paused", "request")
    assert shrink(trace, lambda t: "0/short" in t and "1/paused" in t) == ("0/short", "1/paused")


def test_mutation_sites_are_distinct_and_fail_closed():
    source = (ROOT / LOGIC).read_text()
    changes = {mutate(source, name) for name in MUTATIONS}
    assert len(changes) == len(MUTATIONS) and source not in changes
    with pytest.raises(ValueError):
        mutate("", next(iter(MUTATIONS)))


def test_missing_negative_and_drifted_controls():
    compare = audit_provider.compare
    row = dict(case="relay", arm="other", model="lab", status=200, terminal="response.completed", codes=[], exact=True)
    assert compare([row], "lab")["relay/other"] == "match"
    assert compare([row], "lab")["relay/chain_same"] == "missing"
    assert compare([row], "lab")["relay/orphan"] == "missing"
    assert compare([{**row, "exact": False}], "lab")["relay/other"] == "drift"
    assert compare([{**row, "status": 429}], "lab")["relay/other"] == "inconclusive"
    with pytest.raises(ValueError):
        compare([row, row], "lab")


def test_reject_stale_evidence(tmp_path: Path, monkeypatch):
    report = tmp_path / "empty.json"
    report.write_text(
        json.dumps(
            dict(model="gpt-6-luna", version=audit_provider.CODEX_VERSION, observed_at="2000-01-01T00:00:00Z", rows=[])
        )
    )
    monkeypatch.setattr(sys, "argv", ["audit_provider", "--report", str(report)])
    with pytest.raises(ValueError, match="freshness"):
        audit_provider.main()


def test_every_cross_layer_combination_has_a_generated_witness():
    from scripts.virtual_routes import CROSS, covering_seeds, route_plan

    cases = [route_plan(seed) for seed in covering_seeds(1100)]
    assert {(plan[-1], pool[-1].credential, scope, retries[0]) for plan, pool, retries, scope in cases} == CROSS
    assert len(cases) == 5 * 6 * 2 * 2


def test_stock_gate_rejects_a_missing_binary(monkeypatch, tmp_path):
    from scripts import verify_continuity

    monkeypatch.delenv("LAB_SERVER", raising=False)
    monkeypatch.setattr(sys, "argv", ["verify", "--stock-only", "--out", str(tmp_path / "reports")])
    assert verify_continuity.main() == 1
    assert json.loads((tmp_path / "reports/summary.json").read_text())["checks"]["LAB_SERVER"] == "missing"


def test_full_gate_continues_after_failure_without_scoring_a_partial_run(monkeypatch, tmp_path):
    import subprocess

    from scripts import verify_continuity

    monkeypatch.setattr(verify_continuity, "client_version", lambda: "0.179.0")
    drivers = []

    def fake(cmd, **kwargs):
        assert json.loads((out / "clients.json").read_text())["verdict"] == "failed"
        if cmd[2] == "scripts.audit_provider":
            assert cmd[-2:] == ["--client-version", "0.179.0"]
        drivers.append(cmd[2])
        return subprocess.CompletedProcess(cmd, int(cmd[2] == "scripts.virtual_routes"), "", "")

    monkeypatch.setattr(verify_continuity, "git", lambda *args: b"test-build")

    def stock(*, required, report, faketime=None):
        assert {
            "stock-control-0",
            "stock-generated-0",
            "stock-control-5",
            "stock-generated-5",
        } | verify_continuity.REQUIRED == required
        assert report.name == "paired.json"
        return {"stock-late": "missing_reset", "client:stock-late": "missing_reset"}

    monkeypatch.setattr(verify_continuity, "stock", stock)
    monkeypatch.setattr(verify_continuity, "isolated_env", lambda *args: {})
    monkeypatch.setattr(subprocess, "run", fake)
    out = tmp_path / "reports"
    monkeypatch.setattr(sys, "argv", ["verify", "--out", str(out), "--provider", str(tmp_path / "report.json")])
    assert verify_continuity.main() == 1
    assert drivers == [
        "scripts.paired_continuity",
        "scripts.audit_virtual_account",
        "scripts.audit_conversation",
        "scripts.audit_stress",
        "scripts.challenge_handoffs",
        "scripts.virtual_lifecycle",
        "scripts.virtual_routes",
        "scripts.audit_provider",
    ]
    checks = json.loads((out / "summary.json").read_text())["checks"]
    assert checks["routes"] == "failed_or_incomplete"
    assert checks["stock-late"] == "missing_reset"


def test_joint_graph_and_fences_have_complete_coverage():
    from scripts.check_conversation import audit as explore

    report = explore()
    assert report["states"] == 156800
    assert report["edges"] == 2099840
    assert report["checks"] == 470400
    assert report["fence_checks"] == 5 * 6**5
    assert not report["violations"]


def test_route_gate_requires_one_success_per_witness():
    import xml.etree.ElementTree as ET

    from scripts.virtual_routes import witness_results

    xml = ET.Element("testsuite")
    required = witness_results(xml)
    assert len(required) == 26 + (2 * 2 * 2 + 1) * 4 * 2 and set(required.values()) == {"missing"}
    for name in required:
        ET.SubElement(xml, "testcase", name=name)
    assert set(witness_results(xml).values()) == {"passed"}
    ET.SubElement(xml[0], "skipped")
    ET.SubElement(xml, "testcase", name=xml[1].attrib["name"])
    assert list(witness_results(xml).values()).count("failed_or_incomplete") == 2


def test_lifecycle_gate_rejects_partial_or_duplicate_schedules():
    import xml.etree.ElementTree as ET
    from itertools import product

    from scripts.virtual_conversation import RESUMES
    from scripts.virtual_conversation import replay as conversation
    from scripts.virtual_lifecycle import (
        BOUNDARIES,
        CHALLENGES,
        client_paths,
        pool_paths,
        results,
        stream_paths,
        transfer_paths,
        write_paths,
    )

    assert len(set(client_paths().values())) == 3 * 2 * 2
    assert len(set(transfer_paths().values())) == 4
    pools = list(pool_paths().values())
    assert sum(0 in path.delays for path in pools) == 1
    assert {(path.delays.index(min(path.delays)), path.followup) for path in pools if path.scheduled} == set(
        product(range(3), RESUMES.values())
    )
    refused = ("send", "quota", "1/short", "stop", "1/ready")
    continuations = {conversation((*refused, action)) for action in RESUMES}
    assert len(continuations) == len(RESUMES)
    assert conversation((*refused, "new_request")) in continuations
    assert conversation(("0/short",)) not in continuations
    assert all(state.step("send").owner == 1 for state in continuations)
    assert not set(RESUMES).intersection(conversation(("send", "accept", "quota")).actions())
    assert len(set(stream_paths().values())) == 2 * 3 * 4
    assert len(set(write_paths().values())) == 2 * 2 * 2 * (3 + 4 + 4)
    cases = ET.Element("testsuite")
    expected = results(cases)
    assert len(expected) == 88 + 24 + 48 + 12 + 3 + len(BOUNDARIES) and set(expected.values()) == {"missing"}
    for name in expected:
        if not name.startswith("coverage/"):
            ET.SubElement(cases, "testcase", name=name)
    for family, count in BOUNDARIES.items():
        for i in range(count):
            ET.SubElement(cases, "testcase", name=f"{family}[{i}]")
    assert set(results(cases).values()) == {"passed"}
    # Distinguish a partly exercised dimension from a completely missing one,
    # independent of the order of families in the verifier.
    for count, verdict in ((1, "missing"), (2, "inconclusive")):
        family = next(name for name, size in BOUNDARIES.items() if size == count)
        sample = next(case for case in cases if case.get("name") == f"{family}[0]")
        cases.remove(sample)
        assert results(cases)[f"coverage/{family}"] == verdict
        cases.append(sample)
    ET.SubElement(cases[0], "skipped")
    ET.SubElement(cases, "testcase", name=cases[1].attrib["name"])
    ET.SubElement(cases[2], "failure", message="unsafe settlement")
    ET.SubElement(cases[3], "error")
    outcomes = list(results(cases).values())
    assert outcomes.count("inconclusive") == 3
    assert outcomes.count("unsafe settlement") == 1
    for challenge, (name, key) in CHALLENGES.items():
        control = next(case for case in cases if case.get("name") == f"{name}[{key}]")
        ET.SubElement(control, "failure", message="broken baseline")
        assert results(cases)[challenge] == "inconclusive"


def test_stock_gate_distinguishes_wire_and_client_failures(tmp_path):
    import xml.etree.ElementTree as ET

    from scripts.verify_continuity import REQUIRED, stock_outcomes

    xml = tmp_path / "cases.xml"
    root = ET.Element("testsuite")
    cases = {name: ET.SubElement(root, "testcase", name=f"test_current_client[{name}]") for name in REQUIRED}
    for name in ("stock-schedule-restart", "stock-transfer", "stock-silent-committed"):
        ET.SubElement(ET.SubElement(cases[name], "properties"), "property", name="client_outcome", value="passed")
    ET.SubElement(
        ET.SubElement(cases["stock-late"], "properties"), "property", name="stream_reset_matches", value="True"
    )
    ET.SubElement(cases["stock-transfer"], "failure", message="lost history")
    ET.SubElement(cases["stock-pool-reset-0"], "failure", message="T3 selected the wrong reset")
    ET.SubElement(cases["stock-late"], "failure", message="stock T3 failed to expose the resume deadline")
    ET.SubElement(cases["stock-silent-committed"], "failure", message="terminal stream lost the measured reset")
    ET.SubElement(cases["stock-early"], "failure", message="missed HTTP commitment boundary")
    ET.ElementTree(root).write(xml)
    outcomes = stock_outcomes(xml, 1)
    assert outcomes["stock-late"] == "missing_reset"
    assert outcomes["stock-silent-committed"] == "wire_reset_mismatch"
    assert outcomes["stock-early"] == "inconclusive"
    assert outcomes["stock-schedule-restart"] == "passed"
    assert outcomes["client:stock-transfer"] == "passed" and outcomes["stock-transfer"] == "failed"
    assert outcomes["client:stock-late"] == "missing_reset" and outcomes["stream:stock-late"] == "passed"
    assert outcomes["client:stock-pool-reset-0"] == "wrong_reset"
    assert outcomes["client:stock-owner"] == "inconclusive"  # no positive evidence
    ET.SubElement(root, "testcase", name="test_current_client[stock-schedule-restart]")
    ET.ElementTree(root).write(xml)
    assert stock_outcomes(xml, 1)["client:stock-schedule-restart"] == "inconclusive"


def test_pool_report_keeps_silent_safety_failures_blocking(monkeypatch, tmp_path):
    from scripts import verify_continuity as lab

    def stock(*, required):
        assert required == lab.POOL and len(required) == 11
        return {**dict.fromkeys(("client:" + name for name in required), "passed"), "stock-transfer": "failed"}

    monkeypatch.setattr(lab, "stock", stock)
    monkeypatch.setattr(lab, "client_version", lambda: "test")
    monkeypatch.setattr(lab, "git", lambda *args: b"test-build")
    folder = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["verify", "--pool-only", "--out", str(folder)])
    assert lab.main() == 1
    summary = json.loads((folder / "summary.json").read_text())
    assert summary["clients"]["verdict"] == "passed"
    assert summary["checks"]["stock-transfer"] == "failed"


def test_completed_turns_need_separate_answers_and_no_unexpected_errors():
    from tests.integration.stock_t3 import check_conversation

    runs = [dict(id=i, status="completed") for i in (1, 2)]
    replies = [
        dict(type="assistant_message", runId=i, text="OK", phase="final_answer", status="completed", streaming=False)
        for i in (1, 2)
    ]
    assert check_conversation(runs, replies, completes=True) is None
    for invalid in (replies[1:], replies * 2, [replies[0], dict(replies[1], text="wrong")]):
        with pytest.raises(AssertionError, match="incorrect T3 answer"):
            check_conversation(runs, invalid, completes=True)
    with pytest.raises(AssertionError, match="unexpected T3 error"):
        check_conversation(runs, [*replies, dict(type="error", runId=2)], completes=True)
    failure = {"class": "usage_limit", "code": "usageLimitExceeded"}
    runs[1]["status"] = "failed"
    with pytest.raises(AssertionError, match="unexpected T3 error"):
        check_conversation(runs, [replies[0], dict(type="error", runId=1, failure=failure)], completes=False)


def test_stress_control_requires_the_expected_witness_and_complete_matrix():
    from scripts.audit_stress import score

    row = {"counts": {"streams": 1800}, "violations": {"class": ["stream", 3]}}
    assert score(row, "stream", {"class"}, 0, 1) == "detected"
    assert score(row, "stream", {"class", "deadline"}, 0, 1) == "survived"
    assert score(row, "stream", {"class"}, 0, 2) == "inconclusive"
    assert score({**row, "counts": {"streams": 1799}}, "stream", {"class"}, 0, 1) == "inconclusive"
    baseline = {"counts": {"core": 240, "streams": 1800, "dispatch": 50}, "violations": {}}
    assert score(baseline, "all", set(), 51, 0) == "inconclusive"
    assert score(baseline, "all", set(), 50, 0, require_activity=True) == "inconclusive"
    assert score(baseline, "all", set(), 50, 0) == "clean"


@pytest.mark.parametrize("seed", [670000, 807000, 927194])
def test_stress_detects_truncation_beyond_the_small_graph(monkeypatch, seed):
    from collections import Counter
    from dataclasses import replace

    from scripts import stress_decisions as lab

    original = lab.decide_relocation

    def truncated(request):
        verdict = original(request)
        if verdict.movable and verdict.body:
            items = verdict.body["input"]
            if isinstance(items, list) and len(items) >= 24:
                return replace(verdict, body={**verdict.body, "input": items[1:]})
        return verdict

    counts, errors = Counter(), {}
    lab.sequence(seed, 512, counts, errors)
    assert counts["continued"] and not errors
    monkeypatch.setattr(lab, "decide_relocation", truncated)
    lab.sequence(seed, 512, Counter(), errors)
    failed_seed, step = errors["changed_history"]
    assert failed_seed == seed
    replay = {}
    lab.sequence(failed_seed, step + 1, Counter(), replay)
    assert replay == errors


def test_same_schedule_exposes_disagreement_and_shared_failures(tmp_path):
    import xml.etree.ElementTree as ET
    from dataclasses import replace

    from scripts.paired_continuity import compare, logical, simulate
    from scripts.verify_continuity import paired_results
    from scripts.virtual_lifecycle import generated, paired_plans, representative_seeds

    plans = paired_plans(range(64))
    for first in range(64):
        original, other = representative_seeds(first)
        assert original == first < other < first + 10000
        assert generated(first).scheduled != generated(other).scheduled
        assert len(generated(other).delays) in (2, 4)
    for plan in plans.values():
        result = simulate(plan)
        assert result == logical(plan)
        # Agreement alone would bless a double execution in both drivers.
        duplicate = replace(result, actions=result.actions + 1)
        assert compare(plan, result, duplicate)["disagreement"] == ["actions"]
        assert compare(plan, duplicate, duplicate)["violations"] == ["actions"]

    seed = next(i for i in range(64) if plans[f"stock-generated-{i}"].scheduled)
    cases = paired_plans([seed])
    xml = tmp_path / "results.xml"
    root = ET.Element("testsuite")
    props = {}
    for name, plan in cases.items():
        case = ET.SubElement(root, "testcase", name=f"test_current_client[{name}]")
        result = simulate(plan)
        data = compare(plan, result, result)
        data["clock"] = dict(display_delay=60, requested_delay=60, dispatch_delay=61, base_second=0)
        props[name] = ET.SubElement(
            ET.SubElement(case, "properties"), "property", name="paired", value=json.dumps(data)
        )

    def verdict():
        ET.ElementTree(root).write(xml)
        return paired_results(xml, [seed], dict.fromkeys(cases, "passed"))[f"stock-generated-{seed}"]

    assert verdict()["comparison"] == "equivalent"
    prop = props[f"stock-generated-{seed}"]
    data = json.loads(prop.attrib["value"])
    data["clock"]["dispatch_delay"] = 59
    prop.set("value", json.dumps(data))
    assert verdict()["comparison"] == "pool_only_failure"
    del data["clock"]
    prop.set("value", json.dumps(data))
    assert verdict()["status"] == "inconclusive"
    root.remove(root[0])
    assert verdict()["status"] == "inconclusive"


def test_overnight_prioritizes_witnesses_then_covers_reachable_interactions():
    from itertools import combinations

    from scripts.overnight_continuity import diverse, features
    from scripts.virtual_lifecycle import generated

    plans = {seed: features(generated(seed)) for seed in range(300)}
    duplicate = next((a, b) for a, b in combinations(plans, 2) if plans[a] == plans[b])
    choices = list(diverse(0, len(plans), [*duplicate, duplicate[0]]))
    assert [c.seed for c in choices[:2]] == list(duplicate)
    assert len(choices) == len(set(plans.values())) + 1
    assert choices == list(diverse(0, len(plans), list(duplicate)))
    for size, name in [(2, "pairs"), (3, "triples")]:
        all_interactions = {group for plan in plans.values() for group in combinations(enumerate(plan), size)}
        seen = set()
        for choice in choices:
            seen.update(combinations(enumerate(plans[choice.seed]), size))
            assert getattr(choice, name) == (len(seen), len(all_interactions))
        assert seen == all_interactions


def test_overnight_keeps_earlier_failures_and_stops_before_timeout(tmp_path, monkeypatch):
    from scripts import overnight_continuity as lab

    folder = tmp_path / "campaign"
    clock = [0]
    monkeypatch.setattr(lab, "client_version", lambda: "test")
    monkeypatch.setenv("LAB_SERVER", "lab")
    monkeypatch.setattr(lab, "time", type("Clock", (), {"monotonic": lambda: clock[0]}))

    def offline(module, *args):
        if module == "scripts.paired_continuity":
            lab.write(folder / "simulation.json", dict(violations={}, schedules=100, distinct_shapes=90))
        elif module == "scripts.audit_equivalence":
            lab.write(
                folder / "workload.json", dict(workload=dict(counts=dict(ticks=45), turns=123), history=dict(samples=3))
            )
        else:
            counts = dict(dispatch=524286, stop=1, quota=1, moves=1, continued=1, core=240, streams=1800)
            lab.write(folder / "decisions.json", dict(violations={}, counts=counts))
        return 0

    def stock(*, required, report, faketime=None):
        assert json.loads((folder / "progress.json").read_text())["status"] == "running"
        clock[0] += 600
        if clock[0] == 600:
            return dict.fromkeys(required, "missing")
        lab.write(report, {k: dict(status="passed", comparison="equivalent") for k in required})
        return {prefix + k: "passed" for k in required for prefix in ("", "client:", "paired:")}

    monkeypatch.setattr(lab, "offline", offline)
    monkeypatch.setattr(lab, "stock", stock)
    monkeypatch.setattr(lab, "routes", lambda *_: dict(status="passed"))
    monkeypatch.setattr(lab, "challenge", lambda *_: dict(status="passed"))
    assert lab.run(folder, 5, 30, 15) == 1
    report = json.loads((folder / "progress.json").read_text())
    assert report["stage"] == "finished"
    assert report["status"] == "failed_or_incomplete"
    assert report["comparisons"] == {"inconclusive": 1, "equivalent": 1}


def test_packaged_batch_matches_individual_scoring(tmp_path, monkeypatch):
    import subprocess
    import xml.etree.ElementTree as ET

    from scripts import overnight_continuity as lab
    from scripts import verify_continuity
    from scripts.paired_continuity import compare, logical
    from scripts.virtual_lifecycle import paired_plans

    seeds = [21, 3, 4, 5]
    plans = paired_plans(seeds)
    monkeypatch.setenv("LAB_SERVER", sys.executable)
    monkeypatch.setenv("LAB_CODEX", sys.executable)
    monkeypatch.setattr(verify_continuity, "isolated_env", lambda *args: {})
    calls = []

    def execute(cmd, **kwargs):
        xml = Path(next(arg.split("=", 1)[1] for arg in cmd if arg.startswith("--junitxml=")))
        root = ET.Element("testsuite")
        names = [arg.split("[")[-1].rstrip("]") for arg in cmd if "::" in arg]
        calls.append(names)
        for name in names:
            if name == "stock-generated-3":
                continue
            for _ in range(2 if name == "stock-control-4" else 1):
                test = ET.SubElement(root, "testcase", name=f"test_current_client[{name}]")
                props = ET.SubElement(test, "properties")
                ET.SubElement(props, "property", name="client_outcome", value="passed")
                plan = plans[name]
                outcome = logical(plan)
                data = compare(plan, outcome, outcome)
                if plan.scheduled:
                    data["clock"] = dict(base_second=0, display_delay=60, requested_delay=60, dispatch_delay=61)
                if name == "stock-generated-5":
                    data["packaged"]["actions"] += 1
                ET.SubElement(props, "property", name="paired", value=json.dumps(data))
        ET.ElementTree(root).write(xml)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", execute)
    single = [lab.paired_batch(tmp_path, [n])[0] for n in seeds]
    expected = [json.loads((tmp_path / f"pair-{n}.json").read_text()) for n in seeds]
    assert lab.paired_batch(tmp_path, seeds) == single
    assert [r["status"] for r in single] == ["passed"] + ["failed_or_incomplete"] * 3
    assert [json.loads((tmp_path / f"pair-{n}.json").read_text()) for n in seeds] == expected
    assert calls[-1] == sum(calls[:-1], [])
    # Passing ordinary reports cannot stand in for missing acceleration evidence.
    row = lab.paired_batch(tmp_path, [21], faketime=Path(sys.executable))[0]
    assert row["comparison"] == "inconclusive"
    with pytest.raises(ValueError, match="distinct"):
        lab.paired_batch(tmp_path, [21, 21])


def test_clock_calibration_compares_policy_at_every_minute_phase():
    from copy import deepcopy

    from scripts.calibrate_clients import differences
    from scripts.paired_continuity import compare, logical
    from scripts.virtual_lifecycle import paired_plans

    seeds = [1571867013, 1571865892]
    plans = paired_plans(seeds)

    def observation(phase, accelerated):
        rows = {}
        for name, plan in plans.items():
            target = logical(plan)
            row = compare(plan, target, target)
            row.update(status="passed", client="passed")
            if accelerated:
                row["acceleration"] = dict(restored=name != f"stock-control-{seeds[0]}", skipped_seconds=0)
            if plan.scheduled:
                display = (1 + (phase + min(plan.delays)) // 60) * 60 - phase
                if accelerated:
                    row["acceleration"]["skipped_seconds"] = max(0, display - min(plan.delays) - 5)
                row["clock"] = dict(
                    base_second=phase, display_delay=display, requested_delay=display + 2, dispatch_delay=display + 4
                )
            rows[name] = row
        return rows

    original = observation(0, False)
    for phase in range(60):
        assert differences(seeds, original, observation(phase, True)) == []
    name = f"stock-generated-{seeds[0]}"
    fast = observation(0, True)
    for key, field, value in [
        ("clock", "requested_delay", 59),
        ("clock", "dispatch_delay", 61),
        ("clock", "display_delay", min(plans[name].delays)),
        ("packaged", "actions", 2),
        ("packaged", "recipient", 99),
        ("packaged", "history", []),
        ("acceleration", "skipped_seconds", 37),
        ("acceleration", "restored", False),
    ]:
        altered = deepcopy(fast)
        altered[name][key][field] = value
        assert differences(seeds, original, altered)
    del fast[name]
    assert differences(seeds, original, fast)


def test_snapshot_restores_project_only(tmp_path):
    import sqlite3
    from contextlib import closing

    from tests.integration.client_acceleration import ProjectSnapshot

    snapshot = ProjectSnapshot(tmp_path)
    assert not snapshot.prepare()
    database = snapshot.home / "project.db"
    with closing(sqlite3.connect(database, autocommit=True)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        for table in ("threads", "runs", "projects"):
            db.execute(f"CREATE TABLE orchestration_v2_projection_{table}(id INTEGER)")
        db.execute("INSERT INTO orchestration_v2_projection_projects VALUES (42)")
        snapshot.capture(database)
        db.execute("INSERT INTO orchestration_v2_projection_threads VALUES (1)")
    for _ in range(2):
        assert snapshot.prepare()
        assert not database.exists()
        with closing(sqlite3.connect(snapshot.home / "server/userdata/statev2.sqlite", autocommit=True)) as db:
            assert db.execute("SELECT * FROM orchestration_v2_projection_projects").fetchall() == [(42,)]
            assert not db.execute("SELECT * FROM orchestration_v2_projection_threads").fetchall()
            db.execute("INSERT INTO orchestration_v2_projection_threads VALUES (2)")
        with pytest.raises(AssertionError):
            snapshot.capture(snapshot.home / "server/userdata/statev2.sqlite")


def test_virtual_clock_rejects_missing_interceptor(tmp_path, monkeypatch):
    import time

    from tests.integration.client_acceleration import advance

    offset = tmp_path / "clock"
    offset.write_text("+0")
    monkeypatch.setenv("FAKETIME_TIMESTAMP_FILE", str(offset))
    assert advance(time.time() + 1) == 0
    assert offset.read_text() == "+0"
    with pytest.raises(AssertionError, match="independently"):
        advance(time.time() + 50)


def test_step_requires_the_matching_armed_t3_recovery(monkeypatch):
    import sqlite3
    import time
    from contextlib import closing
    from datetime import UTC, datetime

    from tests.integration import client_acceleration as lab

    now = int(time.time())
    monkeypatch.setattr(lab, "advance", lambda reset: reset - now)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE orchestration_v2_projection_threads(thread_id TEXT, payload_json TEXT)")
        metadata = {"runId": "failed", "resetAt": datetime.fromtimestamp(now + 50, UTC).isoformat(), "autoResume": True}
        db.execute(
            "INSERT INTO orchestration_v2_projection_threads VALUES ('x', ?)",
            (json.dumps({"limitRecovery": metadata}),),
        )
        assert lab.advance_when_armed(db, "x", "failed", now + 50, time.monotonic() + 1, opening=now) == 50
        with pytest.raises(AssertionError):
            lab.advance_when_armed(db, "x", "failed", now + 51, time.monotonic() + 1, opening=now)
        assert not lab.advance_when_armed(db, "x", "failed", now + 50, time.monotonic() + 0.01, opening=now + 30)
        assert not lab.advance_when_armed(db, "x", "other", now + 50, time.monotonic() + 0.01, opening=now)
