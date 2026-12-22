"""Drive a local bridge projection with synthetic histories at observed lengths."""

import json
import sys
from collections import Counter
from time import perf_counter
from typing import Any

from app.core.openai.requests import ResponsesRequest
from app.modules.proxy._service.http_bridge.streaming import _verified_codex_resend
from scripts.check_conversation import ANSWER, ASK, NEXT, OUTPUT


def check_shape(prefix: int, suffix: int, *, invalid: bool) -> bool:
    if not 1 <= prefix <= 1024 or not 2 <= suffix <= 256:
        raise ValueError("history outside profile bounds")
    # Keep the last item a user message. Use canonical wire parts so that
    # normalizing assistant text cannot look like lost history.
    items: list[Any] = [dict(ASK, content="context")] if prefix % 2 == 0 else []
    for i in range(prefix - len(items)):
        message = ASK if i % 2 == 0 else ANSWER
        items.append({**message, "content": [{"type": "input_text" if i % 2 == 0 else "output_text", "text": str(i)}]})
    items.extend([{**OUTPUT["reasoning"], "encrypted_content": str(i)} for i in range(suffix - 2)])
    items.extend([{**ANSWER, "phase": "final_answer"}, NEXT])
    payload = ResponsesRequest.model_validate(dict(model="gpt-5.4", instructions="Answer", input=items))
    result = _verified_codex_resend(
        payload, stored_count=prefix, pending_tool_calls={"missing": "custom_tool_call"} if invalid else {}
    )
    return result is None if invalid else result is not None and result.input == items


def main() -> int:
    profile = json.load(sys.stdin)
    started = perf_counter()
    checked = Counter()
    violations = []
    for key in profile["histories"]:
        prefix, suffix = map(int, key.split("+"))
        for invalid in (False, True):
            checked["invalid" if invalid else "valid"] += 1
            if not check_shape(prefix, suffix, invalid=invalid):
                violations.append([prefix, suffix, invalid])
    print(json.dumps(dict(checked=checked, seconds=round(perf_counter() - started, 3), violations=violations)))
    return int(bool(violations) or not checked)


if __name__ == "__main__":
    raise SystemExit(main())
