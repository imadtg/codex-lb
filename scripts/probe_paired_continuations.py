"""Repeat the December synthetic Free-account comparison with three explicit test credentials."""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import os
import random
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from app.core.clients.codex_version_snapshot import CODEX_VERSION
from app.core.clients.http import close_http_client, init_http_client
from app.core.clients.model_fetcher import fetch_models_for_plan
from app.core.config.settings import get_settings
from scripts import probe_reasoning_number_matrix as matrix
from scripts.probe_cross_account_context_portability import _request, _without_ids, _without_types

Credential = tuple[str, str]


async def _preflight(accounts: list[Credential], models: list[str]) -> None:
    if len({a for a, _ in accounts}) != 3 or any(not a or not t for a, t in accounts):
        raise ValueError("Three distinct disposable accounts are required")
    if get_settings().upstream_base_url != "https://chatgpt.com/backend-api":
        raise ValueError("Unexpected model discovery endpoint")
    await init_http_client()
    try:
        for account, token in accounts:
            catalog = await fetch_models_for_plan(token, account, allow_direct_egress=True)
            if not set(models) <= {m.slug for m in catalog if m.raw.get("visibility") == "list"}:
                raise ValueError("The requested models must appear in every account catalog")
    finally:
        await close_http_client()


def _trial(
    source: Credential,
    target: Credential,
    model: str,
    version: str,
    rng: random.Random,
    group: ThreadPoolExecutor,
    *,
    code: bool,
) -> dict[str, Any]:
    def send(account: Credential, body: dict[str, Any]) -> dict[str, Any]:
        reply = _request(account, body, client_version=version)
        if reply["http_status"] != 200 or reply["terminal"] != "response.completed":
            raise RuntimeError("Provider refused or interrupted a synthetic turn")
        return reply

    body = matrix._source_payload(model)
    if code:
        body["input"][0]["content"][0]["text"] = (
            "Choose a random 16-character code made of lowercase letters and digits. Commit to it privately. "
            "Do not reveal it or any clue in this turn. Reply exactly READY. "
            "In your next reply provide the code you chose."
        )
    result = send(source, body)
    history = result["output"]
    ready = result["text"].strip() == "READY"
    encrypted = any(item.get("type") == "reasoning" and item.get("encrypted_content") for item in history)
    row: dict[str, Any] = {"model": model, "ready": ready, "encrypted": encrypted}
    if not (ready and encrypted):
        return row
    cases = [("a", source, history), ("b", source, history), ("cross", target, history)]
    if not code:
        cases.append(("strip", target, _without_ids(history)))
    cases.append(("omit", target, _without_types(history, {"reasoning"})))
    rng.shuffle(cases)

    def ask(case: tuple[str, Credential, list[dict[str, Any]]]) -> tuple[str, str | None]:
        label, account, items = case
        prompt = matrix._payload(model, items)
        if code:
            prompt["instructions"] = "Follow the user exactly."
            prompt["input"][-1]["content"][0]["text"] = (
                "Return only the exact 16-character code you committed to or UNAVAILABLE if you cannot recall it."
            )
        text = send(account, prompt)["text"].strip()
        valid = re.fullmatch("[a-z0-9]{16}" if code else r"(?:100|[1-9][0-9]?)", text)
        return label, text if valid else None

    answers = dict(group.map(ask, cases))
    row["valid"] = [k for k, v in answers.items() if v]
    row["matches"] = [k for k, v in answers.items() if k != "a" and v and v == answers["a"]]
    if not code:
        row["baseline_is_42"] = answers["a"] == "42"
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-version", default=CODEX_VERSION)
    parser.add_argument("--models", nargs="+", default=["gpt-5.6-luna", "gpt-6-luna"])
    parser.add_argument("--code", action="store_true")
    parser.add_argument("--blocks", type=int, choices=range(1, 5))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--confirm-free-accounts", action="store_true", required=True)
    args = parser.parse_args()
    accounts = [(os.environ[f"FREE_{i}_ACCOUNT_ID"], os.environ[f"FREE_{i}_TOKEN"]) for i in range(3)]
    asyncio.run(_preflight(accounts, args.models))
    rng = random.Random(1821 if args.code else 17122026)
    pairs = list(itertools.permutations(range(3), 2))
    with args.output.open("x") as out, ThreadPoolExecutor(3) as group:
        for block in range(args.blocks or (1 if args.code else 4)):
            if not args.code:
                rng.shuffle(pairs)
            for i, j in pairs:
                for model in rng.sample(args.models, len(args.models)):
                    row = _trial(accounts[i], accounts[j], model, args.client_version, rng, group, code=args.code)
                    print(json.dumps(dict(row, pair=f"{i}{j}", block=block)), file=out, flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(f"Probe stopped ({type(exc).__name__}). Check credentials and catalogs.") from None
