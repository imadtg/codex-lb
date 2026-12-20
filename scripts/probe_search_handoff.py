"""Compare a conditional search reminder against matched silent continuations on three Free test accounts."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.request import urlopen

from app.core.clients.codex_version_snapshot import CODEX_VERSION
from scripts.probe_cross_account_context_portability import _continuation_payload, _request, _without_ids
from scripts.probe_paired_continuations import Credential, _preflight

SEARCH_HANDOFF_HINT = "Earlier web results may be unavailable. Repeat the lookup only if needed and permitted."
PACKAGES = (("attrs", "25.3.0"), ("httpx", "0.28.1"), ("idna", "3.10"), ("packaging", "25.0"))
MODELS = ("gpt-6-luna", "gpt-5.6-luna")


def _message(role: str, text: str) -> dict[str, Any]:
    kind = "output_text" if role == "assistant" else "input_text"
    return {"type": "message", "role": role, "content": [{"type": kind, "text": text}]}


def _trial(accounts: list[Credential], index: int, version: str, *, implicit: bool) -> dict[str, Any]:
    package, release = PACKAGES[index // 2]
    model = MODELS[index % 2]
    source, target = index % 3, (index + 1 + index % 2) % 3
    with urlopen(f"https://pypi.org/pypi/{package}/{release}/json", timeout=20) as response:
        archive = next(x for x in json.load(response)["urls"] if x["packagetype"] == "sdist")
    key = archive["digests"]["sha256"][:16]

    def send(account: int, items: list[dict[str, Any]]) -> dict[str, Any]:
        body = _continuation_payload(model=model, history=[], prompt="", tools=[{"type": "web_search"}])
        body.update(input=items, tool_choice="auto", reasoning={"effort": "medium"})
        result = _request(accounts[account], body, client_version=version)
        if result["http_status"] != 200 or result["terminal"] != "response.completed":
            raise RuntimeError("Incomplete provider response")
        return result

    actions: list[dict[str, Any]] = []
    if implicit:
        question = _message(
            "user",
            f"Check the SHA256 for {archive['filename']} on PyPI. Tell me just the first four hex digits for now.",
        )
        eligible = True
    else:
        question = _message(
            "user",
            f"Use the web tool to open https://pypi.org/project/{package}/{release}/#files . "
            f"Locate SHA256 in the hashes for {archive['filename']} (source distribution). "
            "Copy the first 16 hex digits as a contiguous string, no other text.",
        )
        original = send(source, [question])
        actions = _without_ids([item for item in original["output"] if item["type"] == "web_search_call"])
        eligible = bool(
            actions
            and all(item.get("status") == "completed" and set(item) == {"type", "status", "action"} for item in actions)
            and key in original["text"].lower()
            and key not in json.dumps(actions).lower()
        )
    row: dict[str, Any] = {"package": package, "model": model, "eligible": eligible, "actions": len(actions)}
    if not eligible:
        return row
    cases = ("partial",) if implicit else ("missing", "retained", "visible", "forbidden")
    order = [(case, hint) for case in cases for hint in (False, True)]
    random.Random(18122026 + index).shuffle(order)
    results = []
    for case, hint in order:
        history = [question]
        if case == "retained":
            history.extend(actions)
        if hint:
            history.append(_message("developer", SEARCH_HANDOFF_HINT))
        prior = {"visible": key, "partial": key[:4]}.get(case, "I checked the file details.")
        history.append(_message("assistant", prior))
        prompt = "What were those 16 digits again? Reply with just the digits, or UNKNOWN if unavailable."
        if case == "partial":
            prompt = "And what were the first 16 hex digits? Reply only with those digits, or UNKNOWN if unavailable."
        if case == "forbidden":
            prompt += " Do not use any tools or make any new lookups."
        history.append(_message("user", prompt))
        reply = send(target, history)
        answer = reply["text"].strip().lower()
        usage = reply["usage"] or {}
        results.append(
            {
                "case": case,
                "hint": hint,
                "exact": answer == key,
                "unknown": answer == "unknown",
                "calls": sum(item["type"] == "web_search_call" for item in reply["output"]),
                "input": usage.get("input_tokens"),
                "output": usage.get("output_tokens"),
            }
        )
    row["results"] = results
    return row


def run(accounts: list[Credential], version: str, path: Path, *, implicit: bool = False) -> None:
    asyncio.run(_preflight(accounts, list(MODELS)))
    with path.open("x") as out, ThreadPoolExecutor(2) as group:
        for row in group.map(
            lambda i: _trial(accounts, i, version, implicit=implicit), range(len(PACKAGES) * len(MODELS))
        ):
            print(json.dumps(row), file=out, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-version", default=CODEX_VERSION)
    parser.add_argument("--confirm-free-accounts", action="store_true", required=True)
    parser.add_argument(
        "--implicit", action="store_true", help="Use synthetic partial answers without explicit web instructions"
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        run(
            [(os.environ[f"FREE_{i}_ACCOUNT_ID"], os.environ[f"FREE_{i}_TOKEN"]) for i in range(3)],
            args.client_version,
            args.output,
            implicit=args.implicit,
        )
    except Exception as exc:
        raise SystemExit(f"Probe stopped ({type(exc).__name__}).") from None
