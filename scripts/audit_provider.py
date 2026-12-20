"""Compare fresh synthetic Free-account responses to the lab's portability assumptions."""

from __future__ import annotations

import argparse
import io
import json
import sys
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.core.clients.codex_version_snapshot import CODEX_VERSION

# These are behavioral expectations, not a snapshot of exact provider prose.
CONTROLS = {
    "relay": {"same": "carry", "other": "carry", "chain": "carry", "chain_same": "carry", "orphan": "validation_error"},
    "compaction": {"same": "carry", "other": "carry", "corrupt": "invalid_encrypted_content", "empty": "absent"},
}


def compare(observations: list[dict], model: str) -> dict[str, str]:
    checks = {f"{case}/{arm}": "missing" for case, arms in CONTROLS.items() for arm in arms}
    for row in observations:
        case, arm = row["case"], row["arm"]
        control = CONTROLS[case].get(arm)
        if case == "compaction" and arm == "strip":
            control = "carry"
        name = f"{case}/{arm}"
        if control is None or row["model"] != model or checks.get(name, "missing") != "missing":
            raise ValueError("unexpected, mixed or duplicate observation")
        if row["status"] in (401, 403, 429) or row["status"] >= 500:
            checks[name] = "inconclusive"
            continue
        if control in ("carry", "absent"):
            ok = row["status"] == 200 and row["terminal"] == "response.completed" and not row["codes"]
            ok &= row["exact"] is True if control == "carry" else row["contains"] == [False]
        else:
            ok = control in row["codes"] and row["terminal"] != "response.completed"
        checks[name] = "match" if ok else "drift"
    return checks


def live(model: str, source: int, version: str) -> list[dict]:
    import asyncio
    import os

    from scripts.probe_portable_history import _preflight, trial

    accounts = [(os.environ[f"FREE_{i}_ACCOUNT_ID"], os.environ[f"FREE_{i}_TOKEN"]) for i in range(3)]
    asyncio.run(_preflight(accounts, [model]))
    buf = io.StringIO()
    with redirect_stdout(buf):
        for case in CONTROLS:
            trial(accounts, model, version, case, source)
    return [json.loads(line) for line in buf.getvalue().splitlines()]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--confirm-free-accounts", action="store_true")
    parser.add_argument("--model", choices=["gpt-6-luna", "gpt-5.6-luna"], default="gpt-6-luna")
    parser.add_argument("--client-version", default=CODEX_VERSION)
    parser.add_argument("--source", type=int, choices=range(3), default=0)
    parser.add_argument("--max-age-days", type=int, default=7)
    args = parser.parse_args()
    if args.confirm_free_accounts:
        now = datetime.now(UTC)
        report: dict = dict(
            observed_at=now.isoformat(),
            model=args.model,
            version=args.client_version,
            rows=live(args.model, args.source, args.client_version),
        )
        args.report.write_text(json.dumps(report, indent=2) + "\n")
    else:
        report = json.loads(args.report.read_text())
    if report["version"] != args.client_version or report["model"] != args.model:
        raise ValueError("wrong model or client version")
    age = datetime.now(UTC) - datetime.fromisoformat(report["observed_at"])
    if not timedelta() <= age <= timedelta(days=args.max_age_days):
        raise ValueError("evidence outside freshness window")
    checks = compare(report["rows"], args.model)
    print(json.dumps(checks))
    return int(set(checks.values()) != {"match"})


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        sys.exit(
            f"Provider comparison inconclusive ({type(exc).__name__}). Check evidence age, model and probe inputs."
        )
