"""A synthetic Responses client. Production ASGI, bridge and persistence, no T3 or provider."""

import json
import time

from scripts.continuity_lab import decode


def message(text, role="user"):
    return {"type": "message", "role": role, "content": [{"type": "input_text", "text": text}]}


async def exercise(client, route, token, plan, submissions, public_resets, observations, monkeypatch):
    transcript = []
    runs = []
    actions = 0
    headers = {"Authorization": "Bearer " + token, "session_id": "synthetic", "user-agent": "codex_exec/0.180.0"}

    headers.update({"thread-id": "synthetic", "originator": "codex_cli_rs"})

    async def send(text, *, refused=False):
        nonlocal actions
        headers.pop("x-codex-turn-state", None)
        transcript.append(message(text))
        for _ in range(2):
            wire = json.loads(json.dumps(transcript))
            if text != "Say OK." and not text.startswith("Warmup "):
                if plan.drop and not submissions:
                    # A pre-dispatch disconnect has no provider side effects.
                    submissions.append(json.loads(json.dumps(wire)))
                submissions.append(wire)
            response = await client.post(
                route,
                headers=headers,
                json=dict(
                    model="gpt-6-luna", instructions="Say OK.", prompt_cache_key="synthetic", stream=True, input=wire
                ),
            )
            if response.status_code not in (200, 429):
                raise AssertionError(("route rejected", response.status_code, response.json()["error"]["code"]))
            if refused:
                if response.status_code == 200:
                    _, events = decode(200, response.text)
                    errors = [e["response"]["error"] for e in events if e.get("type") == "response.failed"]
                    if len(errors) == 1 and errors[0].get("type") == "usage_limit_reached":
                        assert errors[0].get("resets_at") == observations["opening"], "wrong streamed reset"
                        raise AssertionError("quota arrived after HTTP commitment")
                assert response.status_code == 429, ("expected refusal", response.status_code)
                error = response.json()["error"]
                assert error["code"] == "usage_limit_reached"
                public_resets.append(error["resets_at"])
                runs.append("quota")
                return
            assert response.status_code == 200, ("unexpected route status", response.status_code)
            _, events = decode(response.status_code, response.text)
            terminals = [
                e
                for e in events
                if e["type"] in ("response.completed", "response.failed", "response.incomplete", "error")
            ]
            assert terminals, "route missing terminal"
            assert [e["type"] for e in terminals] == ["response.completed"], [
                (e["type"], e.get("response", e).get("error", {}).get("code")) for e in terminals
            ]
            output = terminals[0]["response"]["output"]
            assert len(output) == 1
            item = output[0]
            # Codex constructs a new input item from the provider output.
            # Response-only IDs, status and decorations are not replayed.
            if item["type"] == "message":
                transcript.append(
                    dict(
                        type="message",
                        role="assistant",
                        phase="final_answer",
                        content=[dict(type="output_text", text=part["text"]) for part in item["content"]],
                    )
                )
            else:
                transcript.append({k: item[k] for k in ("type", "name", "arguments", "call_id")})
            if item["type"] == "function_call":
                assert item["name"] == "update_plan" and plan.tool and actions == 0
                if token := response.headers.get("x-codex-turn-state"):
                    headers["x-codex-turn-state"] = token
                actions += 1
                transcript.append(dict(type="function_call_output", call_id=item["call_id"], output="Plan updated"))
                continue
            assert [p["text"] for p in item["content"]] == ["OK"]
            assert [e["delta"] for e in events if e["type"] == "response.output_text.delta"] == ["OK"]
            runs.append("completed")
            return
        raise AssertionError("extra tool execution")

    await send("Say OK.")
    for i in range(plan.warmups):
        await send(f"Warmup {i}.")
    if plan.restart == "before":
        transcript = json.loads(json.dumps(transcript))
    if plan.followup[0] == "update":
        transcript.append(message("Retain context.", "developer"))
    await send("Say OK again.", refused=plan.scheduled)
    if plan.scheduled:
        if plan.restart == "waiting":
            transcript = json.loads(json.dumps(transcript))
        if plan.followup[-2] == "update":
            transcript.append(message("Retain context.", "developer"))
        deadline = public_resets[0]
        assert deadline == observations["opening"]
        wall = time.time
        step = max(0, deadline - wall() + 0.01)
        monkeypatch.setattr(time, "time", lambda: wall() + step)
        await send("Continue where you left off.")
    observations.update(actions=actions, runs=tuple(runs))
