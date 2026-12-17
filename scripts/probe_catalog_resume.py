"""Resume Codex twice across a missing catalog entry. All traffic stays on loopback."""

from __future__ import annotations

import http.server
import json
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

from app.core.clients.proxy import _payload_uses_responses_lite
from app.core.openai.requests import ResponsesRequest
from app.modules.proxy.replay_safety import project_codex_replay_input


def catalog_resume(binary: str, catalog: Path) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as directory:
        return _capture(binary, catalog, Path(directory))


def _capture(binary: str, catalog: Path, p: Path) -> dict[str, Any]:
    models = json.loads(catalog.read_text())["models"]
    (p / "cat.json").write_text(json.dumps({"models": [m for m in models if m["slug"] == "gpt-6.3-astra"]}))
    (p / "empty.json").write_text(json.dumps({"models": [m for m in models if m["slug"] == "gpt-6-luna"]}))
    requests: list[dict[str, Any]] = []
    signals = []

    class Relay(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args):
            pass

        def do_POST(self):
            b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(b)
            signals.append(self.headers.get("X-OpenAI-Internal-Codex-Responses-Lite") == "true")
            item = dict(
                type="message",
                id="msg_demo",
                role="assistant",
                status="completed",
                phase="final_answer",
                content=[{"type": "output_text", "text": "OK", "annotations": [], "logprobs": []}],
            )
            r = dict(id=f"resp_{len(requests)}", output=[item], status="completed", object="response")
            frames: list[dict[str, Any]] = [
                dict(type="response.created", response={**r, "status": "in_progress", "output": []}),
                dict(type="response.output_item.added", item={**item, "content": []}, output_index=0),
                dict(
                    type="response.output_text.delta", delta="OK", output_index=0, content_index=0, item_id="msg_demo"
                ),
                dict(type="response.output_item.done", item=item, output_index=0),
                dict(type="response.completed", response=r),
            ]
            data = "".join("event: " + x["type"] + "\ndata: " + json.dumps(x) + "\n\n" for x in frames).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Relay) as srv:
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            for i in (0, 1, 2):
                cat = (
                    'model_catalog_json="' + str(p / "cat.json") + '"\n'
                    if i != 1
                    else 'model_catalog_json="' + str(p / "empty.json") + '"\n'
                )
                (p / "config.toml").write_text(
                    cat
                    + f"""model_provider="lab"
model="gpt-6.3-astra"
[model_providers.lab]
name="lab"
base_url="http://127.0.0.1:{srv.server_port}/backend-api/codex"
wire_api="responses"
supports_websockets=false
env_key="LAB_KEY"
"""
                )
                cmd = [
                    binary,
                    "exec",
                    *(["resume", "--last"] if i else []),
                    "--json",
                    "--skip-git-repo-check",
                    "Reply OK.",
                ]
                r = subprocess.run(
                    cmd,
                    env={"PATH": "/usr/bin:/bin", "LAB_KEY": "fake", "HOME": str(p), "CODEX_HOME": str(p)},
                    cwd=p,
                    capture_output=True,
                    timeout=35,
                )
                r.check_returncode()
        finally:
            srv.shutdown()
            th.join()

    assert signals == [True, False, True]
    prefix = []
    for index, body in enumerate(requests):
        parsed = ResponsesRequest.model_validate({**body, "instructions": body.get("instructions", "")})
        payload = parsed.to_replay_safety_payload()
        assert _payload_uses_responses_lite(parsed.to_payload()) == signals[index]
        items = parsed.input
        assert isinstance(items, list)
        assert items[: len(prefix)] == prefix
        if prefix:
            assert project_codex_replay_input(payload, stored_count=len(prefix), pending_tool_calls={}) is not None
        prefix = items
    return next(tool for tool in requests[1]["tools"] if tool.get("name") == "collaboration")


if __name__ == "__main__":
    binary = shutil.which("codex")
    if not binary:
        raise SystemExit("Install Codex first")
    catalog_resume(binary, Path.home() / ".codex/models_cache.json")
    print("Codex Lite, standard fallback and restored Lite passed")
