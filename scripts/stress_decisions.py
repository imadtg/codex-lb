"""In-process production checks. Invoked in an isolated home by audit_stress."""

from __future__ import annotations

import asyncio
import json
import random
import sys
from collections import Counter
from itertools import product
from pathlib import Path
from time import monotonic

from app.core.balancer.logic import failover_decision
from app.modules.proxy._service.http_bridge import rejected_encrypted_content as rejected
from app.modules.proxy.replay_relocation import RelocationInputs, VerifiedCodexPrefix, decide_relocation
from app.modules.proxy.replay_safety import durable_tool_call_identity
from scripts.check_conversation import ANSWER, ASK, CALL, NEXT, OUTPUT, PREFIX, RESULT
from scripts.check_virtual_account import Adapter
from scripts.virtual_account import CHANGES, Member, advance, predict
from scripts.virtual_conversation import TRANSPORT

WEB = {
    "search": {"type": "search", "queries": ["one", "two"]},
    "open": {"type": "open_page", "url": "https://example.org/"},
    "find": {"type": "find_in_page", "url": "https://example.org/", "pattern": "two"},
    "gap": None,
}
GUARDS = ("file", "visible", "started", "turn", "ambiguous", "session", "single")
BATCHES = ("text", "settled", "later", "changed", "duplicate", "missing", "foreign", "reordered")
ALLOWED = ("text", "settled", "later")
CORE = (TRANSPORT, ("none", *WEB), BATCHES, (False, True))


def check_move(prefix, transport, web, batch, metadata, guard, width, spares):
    raw = list(prefix)
    expected = list(prefix)
    if web != "none":
        item = {"type": "web_search_call", "status": "completed"}
        if action := WEB[web]:
            item["action"] = action
            expected.append(item)
        raw.append({**item, "id": "ws"})
    pending = {}
    if batch == "text":
        raw.extend((ANSWER, NEXT))
        expected.extend((ANSWER, NEXT))
    else:
        if batch == "reordered":
            width = max(2, width)
        calls = [{**CALL, "call_id": f"call_{len(prefix)}_{i}", "arguments": json.dumps([i])} for i in range(width)]
        results = [{**RESULT, "call_id": c["call_id"], "output": str(i)} for i, c in enumerate(calls)]
        for call in calls:
            identity = durable_tool_call_identity(call)
            if not identity:
                raise ValueError("missing test identity")
            pending[call["call_id"]] = identity
        if batch == "changed":
            calls[-1]["arguments"] = "[]"
        if batch == "duplicate":
            results.append(results[0])
        if batch == "foreign":
            results[0]["call_id"] = "unknown"
        if batch == "missing":
            results.pop()
        if batch == "reordered":
            results.reverse()
        raw.extend((*calls, *results))
        if batch == "later":
            raw.extend((NEXT, ANSWER, NEXT))
        expected.extend(raw[len(prefix) + int(web != "none") :])
    body = {"model": "gpt-5.4", "input": raw}
    if metadata:
        body["client_metadata"] = {"originator": "codex_cli_rs"}
    request = RelocationInputs(
        transport=transport,
        payload=json.loads(json.dumps(body)),
        codex_prefix=VerifiedCodexPrefix(len(prefix), pending),
        evidence="ambiguous" if guard == "ambiguous" else "definitive",
        input_file_pinned=guard == "file",
        downstream_output_visible=guard == "visible",
        response_id="started" if guard == "started" else None,
        turn_state_owned=guard == "turn",
        session_identity_bound=guard == "session",
        routing_strategy="single_account" if guard == "single" else "round_robin",
    )
    verdict = decide_relocation(request)
    allowed = batch in ALLOWED and not guard
    decision = failover_decision(
        failure_class="quota",
        downstream_visible=guard == "visible",
        owner_bound=not verdict.movable,
        candidates_remaining=spares,
    )
    if allowed != verdict.movable:
        return "unsafe_move" if verdict.movable else f"stranded/{web}/{batch}/{int(metadata)}"
    if verdict.body != ({**body, "input": expected} if allowed else None):
        return "changed_history"
    if (decision == "failover_next") != (allowed and spares > 0):
        return "failover"
    if decision == "failover_next":
        # Carry the exact accepted handoff into later handoffs, including tool IDs.
        prefix[:] = expected
    return None


def check_rejection():
    rejected.reset()
    for kinds in (("compact",), ("reasoning", "compact"), ("compact", "reasoning")):
        items = [{**(PREFIX | OUTPUT)[kind], "encrypted_content": "shared"} for kind in kinds]
        payload = json.dumps({"input": [ASK, *items, NEXT]})
        rejected.record_rejected(payload)
        cleaned, count = rejected.strip_rejected(payload)
        if json.loads(cleaned)["input"] != [ASK, *(i for i in items if i["type"] == "compaction"), NEXT]:
            return "lost_compaction"
        if count != kinds.count("reasoning"):
            return "wrong_omission_count"
    return None


def sequence(seed, length, counts, errors):
    rng = random.Random(seed)
    size = rng.randint(1, 8)
    pool = (Member(),) * size
    adapter = Adapter(pool)
    prefix: list[dict] = [ASK]
    for step in range(length):
        owner = adapter.selected
        # Bias towards using the live member and exhausting it. Uniform independent
        # credential updates tend to leave most large pools disabled.
        event = rng.choice(("request", "request", "tick", "block", "change", "valid", "clear"))
        if event == "block" and owner is not None:
            action = f"{owner}/{rng.choice(('short', 'long', 'weekly', 'both'))}"
        elif event in ("request", "tick"):
            action = event
        else:
            update = rng.choice(CHANGES) if event in ("block", "change") else event
            action = f"{rng.randrange(size)}/{update}"
        pool = advance(pool, action)
        outcome, issue = adapter.step(pool, action)
        counts[outcome] += 1
        if issue:
            errors.setdefault(issue, [seed, step])
        if event != "block" or owner is None:
            continue
        counts["moves"] += 1
        spares = len(predict(pool).allowed)
        batch = rng.choice((*BATCHES, *ALLOWED))
        guard = rng.choice(GUARDS) if rng.randrange(4) == 0 else ""
        issue = check_move(
            prefix,
            rng.choice(TRANSPORT),
            rng.choice(("none", *WEB)),
            batch,
            rng.choice((False, True)),
            guard,
            rng.randint(1, 5),
            spares,
        )
        if issue:
            errors.setdefault(issue, [seed, step])
        if not issue and not guard and spares and batch in ALLOWED:
            counts["continued"] += 1
            prefix.extend((rng.choice(tuple(OUTPUT.values())), ANSWER, {**NEXT, "content": str(step)}))
            counts["max_items"] = max(counts["max_items"], len(prefix))
            if len(prefix) >= 40 or rng.randrange(12) == 0:
                prefix = [rng.choice(tuple(PREFIX.values())), ASK]


async def run(mode, first, seeds, length):
    started = monotonic()
    counts = Counter()
    errors = {}
    if mode in ("all", "history"):
        for index, case in enumerate(dict.fromkeys(product(*CORE))):
            issue = check_move([ASK], *case, "", 1, 1)
            counts["core"] += 1
            if issue:
                errors.setdefault(issue, ["core", index])
        try:
            if issue := check_rejection():
                errors[issue] = ["rejection", 0]
        finally:
            rejected.reset()
    if mode in ("all", "stream"):
        from scripts.stress_streams import cases, observe

        for index, case in enumerate(dict.fromkeys(cases())):
            for issue in await observe(*case):
                errors.setdefault(issue, ["stream", index, *case])
            counts["streams"] += 1
    if mode == "all":
        for seed in range(first, first + seeds):
            sequence(seed, length, counts, errors)
    return dict(counts=counts, violations=errors, seconds=round(monotonic() - started, 3))


if __name__ == "__main__":
    output, mode, *values = sys.argv[1:]
    result = asyncio.run(run(mode, *map(int, values)))
    Path(output).write_text(json.dumps(result))
    sys.exit(int(bool(result["violations"])))
