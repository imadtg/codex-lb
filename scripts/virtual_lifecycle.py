"""Finite lifecycle schedules. Names double as pytest replay IDs."""

import argparse
import json
import random
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from itertools import product
from pathlib import Path

from scripts.compare_downstream import ROOT, git, isolated_env
from scripts.virtual_conversation import RESUMES


@dataclass(frozen=True)
class ClientPath:
    progress: str
    committed: bool
    restart: bool


def client_paths() -> dict[str, ClientPath]:
    paths = {}
    for progress, committed, restart in product(("silent", "created", "visible"), (False, True), (False, True)):
        name = progress + ("-committed" if committed else "-immediate")
        # Keep the original stock replay names for existing reports.
        name = {"silent-immediate": "early", "visible-committed": "late"}.get(name, name)
        paths["stock-" + name + ("-restart" if restart else "")] = ClientPath(progress, committed, restart)
    return paths


@dataclass(frozen=True)
class Journey:
    """Windows in first-dispatch order. Zero means immediate capacity."""

    delays: tuple[int, ...]
    followup: tuple[str, ...] = ("request",)
    drop: bool = False
    restart: str = ""
    tool: bool = False
    warmups: int = 0
    latency: str = "prompt"
    refresh_during_quota: bool = False

    def provider_delay(self, attempt: int) -> float:
        """One fixed latency budget per journey, in seconds. Attempts are one-based."""
        if self.latency == "spread":
            return 2.5 / len(self.delays)
        if (self.latency == "first" and attempt == 1) or (self.latency == "last" and attempt == len(self.delays)):
            return 2.5
        return 0.0

    @property
    def scheduled(self) -> bool:
        return "continue" in self.followup


def generated(seed: int) -> Journey:
    rng = random.Random(seed)
    size = rng.choice((2, 3, 4))
    first = rng.randrange(size)
    scheduled = bool(rng.getrandbits(1))
    steps = ["request"]
    if scheduled:
        steps.append("continue")
    if rng.getrandbits(1):
        steps.insert(rng.randrange(len(steps)), "update")
    # Leave room for the client to round its deadline up to a minute.
    delays = [rng.randint(180, 600) for _ in range(size)]
    delays[first if scheduled else -1] = rng.randint(18, 25) if scheduled else 0
    return Journey(
        tuple(delays),
        tuple(steps),
        bool(rng.getrandbits(1)),
        rng.choice(("", "before", "waiting") if scheduled else ("", "before")),
        bool(rng.getrandbits(1)),
        rng.randrange(3),
        # Draw last so historical seeds retain their account and message order.
        rng.choice(("prompt", "first", "last", "spread")),
        scheduled and bool(random.Random(f"catalog/{seed}").getrandbits(1)),
    )


def paired_plans(seeds) -> dict[str, Journey]:
    plans = {}
    for seed in seeds:
        plan = generated(seed)
        plans[f"stock-generated-{seed}"] = plan
        plans[f"stock-control-{seed}"] = replace(plan, delays=(min(plan.delays),))
    return plans


def representative_seeds(first: int) -> tuple[int, int]:
    """Keep the original draw. Sample the opposite outcome at a measured pool size."""
    profile = json.loads((ROOT / "docs/evidence/continuity-shapes-2026-12-21.json").read_text())
    weights = {int(size): weight for size, weight in profile["pools"].items() if 2 <= int(size) <= 4}
    width = random.Random(first).choices(list(weights), weights=list(weights.values()))[0]
    scheduled = generated(first).scheduled
    for seed in range(first + 1, first + 10000):
        plan = generated(seed)
        if plan.scheduled != scheduled and len(plan.delays) == width:
            return first, seed
    raise ValueError("simulation failed to cover both recovery paths at the sampled pool size")


def transfer_paths():
    return {
        "stock-transfer" + ("-drop" if drop else "") + ("-restart" if restart else ""): Journey(
            (3600, 0), drop=drop, restart="before" if restart else ""
        )
        for drop, restart in product((False, True), repeat=2)
    }


def pool_paths() -> dict[str, Journey]:
    """Cross the reopening order with retained input. Zero means immediate capacity."""
    paths = {"stock-pool-transfer": Journey((300, 200, 0))}
    for first, (name, followup) in product(range(3), RESUMES.items()):
        suffix = name.removeprefix("resume").replace("_", "-")
        delays = tuple(20 if i == first else 240 + 60 * i for i in range(3))
        paths[f"stock-pool-reset-{first}{suffix}"] = Journey(delays, followup)
    return paths


def journeys() -> dict[str, Journey]:
    return {
        **transfer_paths(),
        **pool_paths(),
        "stock-schedule": Journey((20,), RESUMES["resume"]),
        "stock-schedule-restart": Journey((20,), RESUMES["resume"], restart="waiting"),
    }


def interleave(chain: tuple[str, ...], event: str):
    """All linear extensions of one ordered chain and one independent event."""
    for i in range(len(chain) + 1):
        yield (*chain[:i], event, *chain[i:])


@dataclass(frozen=True)
class WritePath:
    format: str
    prefix: int
    tail: bool
    steps: tuple[str, ...]

    @property
    def stored(self) -> bool:
        # The batch was extracted under the initial lease.
        return self.steps[0] == "write"

    @property
    def replayable(self) -> bool:
        return self.stored and "ack" in self.steps


def write_paths() -> dict[str, WritePath]:
    """Cancel at each cut of write -> ack. Move a successor claim through every gap."""
    paths = {}
    for fmt, prefix, tail in product(("rows_v1", "chunks_v2"), (0, 2), (True, False)):
        for chain in (("cancel",), ("write", "cancel"), ("write", "ack")):
            for steps in (chain, *interleave(chain, "claim")):
                name = "-".join((fmt, str(prefix), *steps))
                paths[name if tail else name + "-empty"] = WritePath(fmt, prefix, tail, steps)
    return paths


@dataclass(frozen=True)
class StreamPath:
    route: str
    progress: str
    steps: tuple[str, ...]


def stream_paths() -> dict[str, StreamPath]:
    """The peer may finish at any point while a disconnected client comes back."""
    paths = {}
    for route, progress, steps in product(
        ("native", "v1"), ("headers", "created", "visible"), interleave(("disconnect", "return", "complete"), "peer")
    ):
        paths["-".join((route, progress, *steps))] = StreamPath(route, progress, steps)
    return paths


def committed_bridge_paths():
    """Cross a real bridge pool walk with each kind of terminal quota evidence."""
    return {
        f"{route}-{case}": (route, case)
        for route, case in product(
            ("native", "v1"), ("single", "earlier_owner", "earlier_spare", "type_only", "message_only", "no_reset")
        )
    }


def refusal_paths():
    """Hold the last provider at each side of HTTP commitment, including a pool walk."""
    return {
        f"{client}-{size}-{shape}-{phase}" + ("-measured" if measured else ""): (client, size, shape, phase, measured)
        for client, size, shape, phase, measured in product(
            ("generic", "codex", "v1"), (1, 3), ("coded", "plain"), ("before", "committed"), (False, True)
        )
    }


# Require each independent dimension even when a file is excluded from collection.
BOUNDARIES = {
    "test_successive_transfers": 12,
    "test_history_envelope": 3 * 51,
    "test_instruction_transition": 2 * 2,
    "test_exchange_boundaries": 1,
    "test_provider_cuts": 3,
    "test_refusal_position": 7 * 2 * 2 * 2,
    "test_delayed_refusal": 3 * 4,
    "test_commit_boundary": 2 * 3 * 2,
    "test_release_boundary": 2**3,
    "test_cold_proof": 3 * 6,
    "test_anchor_lifetime": 4 * 2,
    "test_queue_progress": 2**3,
    "test_bridge_stop": 2 * 3,
    "test_bridge_capacity": 2 * (1 + 3 + 5 + 7),
    "test_http_capacity": 2 * (1 + 3 + 5 + 7),
    "test_socket_capacity": 2 * (1 + 3 + 5 + 7),
    "test_committed_exhaustion": 2 * 2,
    "test_branch_recovery": 2 * 4,
    "test_first_available": 3 + 17,
    "test_refusal_chain": 6 * 3,
    "test_provider_terminal": 3 * 3,
    "test_socket_retry_guard": 11,
    "test_reset_scope": 7,
    "test_operation_scope": 2,
    "test_local_restart": 6,
    "test_rejected_context": 4,
    "test_tool_ownership": 2 * 5,
    "test_profile_redaction": 1,
    "test_profile_sizes": 5,
    "test_owner_admission": 2 * 2,
    "test_switch_evidence": 3,
    "test_identity_partition": 2 * 3,
    "test_anchor_control": 3,
    "test_agent_receipt": 3 * 2,
    "test_refusal_precedence": 3 * 3,
    "test_receipt_delivery": 2 * 2,
    "test_stream_identity": 2 * 3,
    "test_idle_window": 2 * 3 * 2,
    "test_superseded_write": 2 * 2,
    "test_admission_precedence": 2 * 3,
    "test_receipt_access": 2 * 2,
    "test_status_evidence": 2 * 3,
    "test_refresh_publication": 4,
    "test_rejected_prefix": 2 * 2,
    "test_reconnect_teardown": 2 * 2,
    "test_fresh_refusal": 2 * 2,
    "test_transition_origin": 3 * 2,
    "test_replay_opening": 2 * 2 * 4,
    "test_replay_uncertainty": 12,
    "test_trace_limits": 5,
    "test_trace_isolation": 1,
    "test_untrusted_log": 1,
    "test_running_replay": 1,
    "test_parallel_exclusions": 2 * 3 * 3,
    "test_authorized_snapshot": 2 * 7,
    "test_measured_windows": 2 * 5,
    "test_mixed_evidence": 3 * 3,
    "test_scoped_deadline": 2,
    "test_long_metadata": 3 * 3 * 4,
    "test_payload_boundaries": 3 * 3 * 3 * 2,
}


CHALLENGES = {
    "test_cancel_challenge": ("test_write_schedule", "chunks_v2-2-claim-cancel"),
    "test_replay_challenge": ("test_write_schedule", "rows_v1-2-write-claim-ack"),
    "test_isolation_challenge": ("test_stream_schedule", "native-visible-disconnect-return-peer-complete"),
}


def results(root: ET.Element) -> dict[str, str]:
    expected = {
        "test_write_schedule": write_paths(),
        "test_stream_schedule": stream_paths(),
        "test_refusal_schedule": refusal_paths(),
        "test_committed_bridge_schedule": committed_bridge_paths(),
    }
    outcomes = {f"{name}[{key}]": "missing" for name, paths in expected.items() for key in paths}
    outcomes.update(dict.fromkeys(CHALLENGES, "missing"))
    witnesses: dict[str, set[str]] = {key: set() for key in BOUNDARIES}
    for case in root.iter("testcase"):
        name = case.attrib["name"]
        family = name.partition("[")[0]
        if family in witnesses:
            witnesses[family].add(name)
            outcomes.setdefault(name, "missing")
        if (
            name not in outcomes
            or outcomes[name] != "missing"
            or case.find("error") is not None
            or case.find("skipped") is not None
        ):
            outcomes[name] = "inconclusive"
        elif (failure := case.find("failure")) is not None:
            msg = failure.get("message", "")
            outcomes[name] = next(
                (
                    reason
                    for reason in (
                        "lost subscription classification",
                        "wrong subscription deadline",
                        "last refusal lost",
                        "unsafe settlement",
                        "wrong owner accepted batch",
                        "replayed incomplete turn",
                        "changed durable events",
                        "cross-stream delta",
                        "duplicate dispatch",
                        "wrong response owner",
                        "lost or duplicated stream events",
                    )
                    if reason in msg
                ),
                "inconclusive" if "Timeout" in msg else "failed",
            )
        else:
            outcomes[name] = "passed"
    for family, names in witnesses.items():
        if len(names) != BOUNDARIES[family]:
            outcomes[f"coverage/{family}"] = "inconclusive" if names else "missing"
    for challenge, (name, key) in CHALLENGES.items():
        control = f"{name}[{key}]"
        if outcomes[challenge] == "passed" and outcomes[control] != "passed":
            outcomes[challenge] = "inconclusive"
    return outcomes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="lifecycle-") as directory:
        state = Path(directory)
        xml = state / "report.xml"
        process = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "--tb=short",
                "--show-capture=no",
                "--timeout=60",
                f"--junitxml={xml}",
                "tests/unit/test_recovery_decisions.py",
                "tests/unit/test_continuity_dimensions.py",
                "tests/unit/test_quota_replay.py",
                "tests/integration/test_continuity_dimensions_public.py",
                "tests/integration/test_recovery_store.py",
                "tests/integration/test_recovery_routes.py",
                "tests/unit/test_continuity_boundaries.py",
                "tests/unit/test_stream_boundaries.py",
                "tests/integration/test_transaction_boundaries.py",
                "tests/integration/test_virtual_writes.py",
                "tests/integration/test_virtual_streams.py",
                "tests/integration/continuity_refusal_cases.py",
                "tests/integration/continuity_lifecycle_challenges.py",
            ],
            cwd=ROOT,
            env=isolated_env(ROOT, state),
        )
        observed = results(ET.parse(xml).getroot() if xml.exists() else ET.Element("testsuite"))
    ok = process.returncode == 0 and set(observed.values()) == {"passed"}
    report = dict(
        base=git("rev-parse", "HEAD").decode().strip(),
        dirty=bool(git("status", "--porcelain")),
        passed=ok,
        cases=observed,
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    return int(not ok)


if __name__ == "__main__":
    raise SystemExit(main())
