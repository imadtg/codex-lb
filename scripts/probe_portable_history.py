"""Live synthetic Free-account probes. No user history, real tools, or secret output."""

from __future__ import annotations

import argparse
import asyncio
import copy
import json
import os
import secrets
import shutil
from pathlib import Path
from typing import Any

from app.core.clients.codex_version_snapshot import CODEX_VERSION
from scripts import probe_cross_account_context_portability as port
from scripts.probe_catalog_resume import catalog_resume
from scripts.probe_paired_continuations import Credential, _preflight

Item = dict[str, Any]
LOOKUP = {
    "type": "function",
    "name": "lookup",
    "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    "strict": True,
}


def user(text: str) -> Item:
    return {"role": "user", "content": [{"type": "input_text", "text": text}]}


def trial(accounts: list[Credential], model: str, version: str, case: str, source: int) -> None:
    target = (source + 1) % len(accounts)

    def send(index: int, items: list[Item], **options: Any) -> Item:
        body = port._continuation_payload(model=model, history=[], prompt="")
        body.update(input=items, **options)
        return port._request(accounts[index], body, client_version=version)

    def report(arm: str, reply: Item, expected: str) -> None:
        print(
            json.dumps(
                {
                    "model": model,
                    "case": case,
                    "arm": arm,
                    "status": reply["http_status"],
                    "terminal": reply["terminal"],
                    "codes": reply["error_codes"],
                    "exact": reply["text"].strip() == expected,
                    "contains": [key in reply["text"] for key in expected.split()],
                }
            ),
            flush=True,
        )

    code = secrets.token_hex(10)
    if case == "resume":
        # Named values make omissions independently scoreable, even when
        # nothing in the continuation reveals the answer.
        alpha, beta, gamma = (secrets.token_hex(4) for _ in range(3))
        first = user(f"Save ALPHA={alpha} for later. Reply only OK.")
        origin = send(source, [first])
        if origin["terminal"] != "response.completed" or origin["text"].strip() != "OK":
            raise ValueError("Missing source acknowledgement")
        prior = [
            first,
            {"role": "assistant", "phase": "final_answer", "content": [{"type": "output_text", "text": "OK"}]},
        ]
        update = {"role": "developer", "content": [{"type": "input_text", "text": f"Save BETA={beta} for later."}]}
        unanswered = user(f"Save GAMMA={gamma} for later.")
        resume = user(
            "Continue where you left off. Copy the values of ALPHA, BETA and GAMMA in order, separated by spaces. "
            "Use UNKNOWN for a missing value. No labels."
        )
        for arm, index, tail, expected in [
            ("same", source, [update, unanswered], f"{alpha} {beta} {gamma}"),
            ("other", target, [update, unanswered], f"{alpha} {beta} {gamma}"),
            ("as_user", target, [{**update, "role": "user"}, unanswered], f"{alpha} {beta} {gamma}"),
            ("no_update", target, [unanswered], f"{alpha} UNKNOWN {gamma}"),
            ("no_request", target, [update], f"{alpha} {beta} UNKNOWN"),
        ]:
            report(arm, send(index, [*prior, *tail, resume]), expected)
        # Instruction following is a different observation from repeating
        # a developer-provided value. Change only the requested separator.
        rule = {
            "role": "developer",
            "content": [{"type": "input_text", "text": "Use a slash instead of the default separator for pairs."}],
        }
        pair = user(
            "Continue where you left off. Print only the ALPHA and GAMMA values in order. "
            "The default separator is a comma. No spaces."
        )
        for arm, index, instructions, separator in [
            ("rule_same", source, [rule], "/"),
            ("rule_other", target, [rule], "/"),
            ("no_rule", target, [], ","),
        ]:
            report(arm, send(index, [*prior, *instructions, unanswered, pair]), alpha + separator + gamma)
        return
    if case == "long":
        receipts = [secrets.token_hex(5) for _ in range(64)]
        history = [user("Collect receipts from the calls.")]
        for i, value in enumerate(receipts):
            history.extend(
                [
                    {"type": "function_call", "name": "lookup", "call_id": f"call_{i}", "arguments": "{}"},
                    {
                        "type": "function_call_output",
                        "call_id": f"call_{i}",
                        "output": f"Receipt {i}: {value}. " + "context " * 250,
                    },
                ]
            )
        prompt = user("Return receipt codes for 0, 31 and 63 in order, separated by one space. No labels.")
        expected = " ".join(receipts[i] for i in (0, 31, 63))
        for arm, account, items in [
            ("same", source, history),
            ("other", target, history),
            ("missing", target, history[:63] + history[65:]),
        ]:
            report(arm, send(account, [*items, prompt], tools=[LOOKUP], tool_choice="none"), expected)
        return
    if case == "relay":
        prompt = user("Use lookup once. Output just its receipt value, unchanged.")
        origin = send(source, [prompt], tools=[LOOKUP], tool_choice="required")
        call = next(t for t in origin["output"] if t["type"] == "function_call")
        result = {"type": "function_call_output", "call_id": call["call_id"], "output": code}
        history = [prompt, *port._without_ids(origin["output"]), result]
        owner = send(source, history, tools=[LOOKUP], tool_choice="none")
        report("same", owner, code)
        chain = [*history, *port._without_ids(owner["output"]), user("Repeat the same receipt.")]
        report("chain_same", send(source, chain, tools=[LOOKUP], tool_choice="none"), code)
        for arm, items in [("other", history), ("chain", chain), ("orphan", [result])]:
            report(arm, send(target, items, tools=[LOOKUP], tool_choice="none"), code)
        return
    if case == "compaction":
        seed = [
            user(
                "Keep the following exact study code in the conversation summary for later recall: "
                + code
                + ". Do not reveal it now."
            ),
            {"role": "assistant", "content": [{"type": "output_text", "text": "OK"}]},
            {"type": "compaction_trigger"},
        ]
        origin = send(source, seed)
        (item,) = [t for t in origin["output"] if t["type"] == "compaction"]
        prompt = user("Return just the exact study code retained from before, or UNKNOWN if not available.")
    else:
        binary = shutil.which("codex")
        if not binary:
            raise RuntimeError("Codex is required for the current reserved mailbox schema")
        # Only the built-in tool schema leaves the isolated catalog probe.
        tool = catalog_resume(binary, Path.home() / ".codex/models_cache.json")
        origin = send(
            source,
            [user("Use collaboration.send_message with target lab and message containing only the receipt: " + code)],
            tools=[tool],
            tool_choice="auto",
        )
        (call,) = [t for t in origin["output"] if t["type"] == "function_call"]
        if call["name"] != "send_message" or call["namespace"] != "collaboration":
            raise ValueError("Unexpected simulated operation")
        message = json.loads(call["arguments"])["message"]
        if not isinstance(message, str) or len(message) < 100:
            raise ValueError("Missing ciphertext")
        item = {
            "type": "agent_message",
            "author": "worker",
            "recipient": "lab",
            "content": [
                {"type": "input_text", "text": "Receipt delivery"},
                {"type": "encrypted_content", "encrypted_content": message},
            ],
        }
        prompt = user("Reply with the exact receipt code in the delivery, or UNKNOWN if absent.")
    if code in json.dumps([item, prompt]):
        raise ValueError("Marker leaked into the recipient prompt")
    bad: Item = copy.deepcopy(item)
    encrypted = bad if case == "compaction" else bad["content"][1]
    x = encrypted["encrypted_content"]
    mid = len(x) // 2
    encrypted["encrypted_content"] = x[:mid] + ("A" if x[mid] != "A" else "B") + x[mid + 1 :]
    for arm, index, items in [
        ("same", source, [item]),
        ("other", target, [item]),
        ("strip", target, port._without_ids([item])),
        ("corrupt", target, [bad]),
        ("empty", target, []),
    ]:
        if arm == "strip" and "id" not in item:
            continue
        report(arm, send(index, [*items, prompt]), code)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=["compaction", "delivery", "long", "relay", "resume"])
    parser.add_argument("--model", choices=["gpt-5.6-luna", "gpt-6-luna"], required=True)
    parser.add_argument("--client-version", default=CODEX_VERSION)
    parser.add_argument("--source", choices=range(3), type=int, default=0)
    parser.add_argument("--confirm-free-accounts", action="store_true", required=True)
    args = parser.parse_args()
    accounts = [(os.environ[f"FREE_{i}_ACCOUNT_ID"], os.environ[f"FREE_{i}_TOKEN"]) for i in range(3)]
    asyncio.run(_preflight(accounts, [args.model]))
    trial(accounts, args.model, args.client_version, args.case, args.source)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(f"Probe interrupted ({type(exc).__name__}). No conclusion.") from None
