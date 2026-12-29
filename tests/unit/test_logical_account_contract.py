"""Guard the limits of the offline proof and verify the checker itself."""

import ast
import inspect
import itertools
import shutil
import textwrap

import pytest

from app.core.balancer import logic
from app.modules.proxy import replay_relocation, replay_safety
from app.modules.proxy.usage_refusal import UsageRefusal
from scripts import audit_equivalence as audit
from scripts import challenge_equivalence as challenge

pytestmark = pytest.mark.unit


def test_integer_partitions():
    assert audit.failover_partition() == {"cases": 80, "violations": []}
    # The only observable facts about two integer deadlines in this method
    # are absence and relative order. Reject an extension of this language
    # until the finite partition has been reviewed.
    fn = ast.parse(textwrap.dedent(inspect.getsource(UsageRefusal.earliest))).body[0]
    assert isinstance(fn, ast.FunctionDef)
    permitted = (
        ast.If,
        ast.Return,
        ast.BoolOp,
        ast.Or,
        ast.And,
        ast.Compare,
        ast.Is,
        ast.IsNot,
        ast.Lt,
        ast.Gt,
        ast.Name,
        ast.Attribute,
        ast.Constant,
        ast.Load,
    )
    for stmt in fn.body:
        for node in ast.walk(stmt):
            assert isinstance(node, permitted)
            if isinstance(node, ast.Name):
                assert node.id in ("self", "other")
            if isinstance(node, ast.Attribute):
                assert node.attr == "resets_at" and isinstance(node.value, ast.Name)
            if isinstance(node, ast.Constant):
                assert node.value is None
            if isinstance(node, ast.Compare):
                assert len(node.ops) == 1
                if isinstance(node.ops[0], (ast.Is, ast.IsNot)):
                    assert isinstance(node.comparators[0], ast.Constant)
                else:
                    assert isinstance(node.left, ast.Attribute) and isinstance(node.comparators[0], ast.Attribute)
            if isinstance(node, ast.If):
                assert isinstance(node.test, (ast.BoolOp, ast.Compare))
            if isinstance(node, ast.BoolOp):
                assert all(isinstance(v, (ast.Compare, ast.BoolOp)) for v in node.values)
            if isinstance(node, ast.Return):
                assert isinstance(node.value, ast.Name)
    deadlines = (UsageRefusal(None), UsageRefusal(1), UsageRefusal(2))
    for left, right in itertools.product(deadlines, (None, *deadlines)):
        known = [v.resets_at for v in (left, right) if v and v.resets_at is not None]
        assert left.earliest(right).resets_at == min(known, default=None)


def test_backoff_partition():
    # For ordinary nonnegative integer counts, comparisons with 0 and 1 have
    # exactly three regions. Reject a new observation of the count until the
    # contract (including its domain) has been revisited.
    fn = ast.parse(inspect.getsource(logic._backoff_fallback_allowed)).body[0]
    assert isinstance(fn, ast.FunctionDef)
    for statement in fn.body:
        for node in ast.walk(statement):
            assert isinstance(
                node,
                (
                    ast.If,
                    ast.Expr,
                    ast.Constant,
                    ast.Return,
                    ast.BoolOp,
                    ast.Or,
                    ast.And,
                    ast.UnaryOp,
                    ast.Not,
                    ast.Compare,
                    ast.LtE,
                    ast.Gt,
                    ast.Name,
                    ast.Load,
                ),
            )
            if isinstance(node, ast.Name):
                assert node.id in ("enabled", "candidate_count", "hard_owner", "blocked_peer")
            if isinstance(node, ast.Compare):
                assert len(node.ops) == 1
                assert isinstance(node.left, ast.Name) and node.left.id == "candidate_count"
                assert isinstance(node.comparators[0], ast.Constant) and node.comparators[0].value in (0, 1)
    for enabled, hard, blocked in itertools.product((False, True), repeat=3):
        # Without an exception a lone transient failure waits. When fallback
        # is disabled no number of waiting accounts authorizes a retry.
        expected = (False, enabled and (hard or blocked), enabled)
        for count, allowed in enumerate(expected):
            assert (
                logic._backoff_fallback_allowed(
                    enabled=enabled, candidate_count=count, hard_owner=hard, blocked_peer=blocked
                )
                is allowed
            )


def test_backoff_schedule():
    assert [logic._error_backoff_seconds(n) for n in range(9)] == [0, 0, 0, 30, 60, 120, 240, 300, 300]
    assert logic._error_backoff_seconds(10**12) == 300


def test_deadline_and_history_controls():
    checks = {check for module, name, _, _ in challenge.inventory() for check in challenge.checks(module, name, "full")}
    for check in checks:
        assert check() is None, check.__name__


def test_injection_reaches_imported_projection_and_restores_it():
    original = replay_safety.project_codex_replay_input
    assert replay_relocation.project_codex_replay_input is original
    sites = [s for s in challenge.inventory() if s[1] == original.__name__]
    assert any(challenge.trial(site)[1] == "detected" for site in sites)
    assert replay_relocation.project_codex_replay_input is replay_safety.project_codex_replay_input is original


def different_partition(candidates_remaining):
    return candidates_remaining == 2


def test_unapproved_integer_partition_breaks_the_proof(monkeypatch):
    monkeypatch.setattr(logic, "failover_decision", different_partition)
    with pytest.raises(ValueError, match="partition"):
        audit.failover_partition()


@pytest.mark.skipif(not shutil.which("c++"), reason="compiled campaign needs a C++20 compiler")
@pytest.mark.parametrize("paced,churn", [(False, False), (True, False), (True, True)])
def test_compiled_stream_conserves_turns(paced, churn):
    result, examples = audit.campaign(19, 4096, 32, paced=paced, churn=churn)
    assert not result["violations"]
    counts = result["counts"]
    assert (counts["changes"] > 0) is churn
    assert (counts["during_dispatch"] > 0) is churn
    assert counts["completed"] + counts["refusals"] + counts["stopped"] == 4096
    assert counts["lookups"] == 4096 + counts["refusals"] - counts["after_acceptance"]
    assert counts["overlap"] and counts["ticks"] and counts["rare"]
    assert len({e[0] for e in examples}) == len(examples) == 32 + counts["rare"]
    histories = audit.replays(19, examples)
    assert histories["counts"]["resumed"] > 0
    assert not histories["violations"]
