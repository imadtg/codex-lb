"""Finite lifecycle schedules. Names double as pytest replay IDs."""

import argparse
import json
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from itertools import product
from pathlib import Path

from scripts.compare_downstream import ROOT, git, isolated_env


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
        ("native", "v1"), ("created", "visible"), interleave(("disconnect", "return", "complete"), "peer")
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
    for case in root.iter("testcase"):
        name = case.attrib["name"]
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
