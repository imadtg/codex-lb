#!/usr/bin/env python3
"""Optional T3 stdio launcher. Preserve full HTTP resends and recover late Codex quota times."""

from __future__ import annotations

import http.client
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit


def lookup(base: str, key_file: Path, client: str, thread: str, turn: str) -> int | None:
    # Only the operator chooses the origin. Never redirect a proxy key, even to another HTTPS host.
    url = urlsplit(base)
    if url.username is not None or url.query or url.fragment or not url.hostname:
        return None
    if url.scheme == "https":
        connection = http.client.HTTPSConnection(url.hostname, url.port, timeout=2)
    elif url.scheme == "http" and url.hostname in ("127.0.0.1", "::1"):
        connection = http.client.HTTPConnection(url.hostname, url.port, timeout=2)
    else:
        return None
    try:
        key = key_file.read_text().strip()
        if not key or not key.isprintable():
            return None
        connection.request(
            "GET",
            url.path.rstrip("/") + "/turn-reset",
            headers={
                "Authorization": "Bearer " + key,
                "X-Codex-LB-Reset-Client": client,
                "X-Codex-LB-Reset-Thread": str(uuid.UUID(thread)),
                "X-Codex-LB-Reset-Turn": str(uuid.UUID(turn)),
            },
        )
        response = connection.getresponse()
        if response.status != 200:
            return None
        deadline = json.loads(response.read(1024))["resets_at"]
        return deadline if type(deadline) is int and deadline > time.time() else None
    finally:
        connection.close()


def enrich(line: bytes, fetch: Callable[[str, str], int | None]) -> bytes:
    if b"usageLimitExceeded" not in line:
        return line
    try:
        msg = json.loads(line)
        params = msg["params"]
        if msg["method"] == "turn/completed" and params["turn"]["status"] == "failed":
            turn, error = params["turn"]["id"], params["turn"]["error"]
        elif msg["method"] == "error" and params["willRetry"] is False:
            turn, error = params["turnId"], params["error"]
        else:
            return line
        if error["codexErrorInfo"] != "usageLimitExceeded" or "try again at" in error["message"].lower():
            return line
        deadline = fetch(params["threadId"], turn)
        if deadline is None:
            return line
        when = datetime.fromtimestamp(deadline)
        day = when.day
        suffix = "th" if 11 <= day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
        month = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[when.month - 1]
        meridiem = "PM" if when.hour >= 12 else "AM"
        stamp = f"{month} {day}{suffix}, {when.year} {when.hour % 12 or 12}:{when.minute:02} {meridiem}"
        error["message"] += f" Try again at {stamp}."
        return json.dumps(msg, separators=(",", ":")).encode() + b"\n"
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, http.client.HTTPException):
        return line


def main() -> int:
    binary = os.getenv("LB_CODEX_BINARY", "codex")
    args = sys.argv[1:]
    base = os.getenv("LB_RESET_BASE_URL")
    if (
        not base
        or "app-server" not in args
        or any(a.removeprefix("--listen=").startswith(("ws://", "wss://", "unix://")) for a in args)
    ):
        os.execvp(binary, [binary, *args])
    provider = os.getenv("LB_RESET_PROVIDER", "codex-lb")
    if not re.fullmatch("[a-zA-Z0-9_-]+", provider):
        raise SystemExit("invalid LB_RESET_PROVIDER")
    key_file = Path(os.getenv("LB_RESET_KEY_FILE", "~/.config/codex-lb/client-api-key")).expanduser()
    client = str(uuid.uuid4())
    setting = f'model_providers.{provider}.http_headers.X-Codex-LB-Reset-Client="{client}"'
    last: tuple[str, str, int | None] | None = None

    def fetch(thread: str, turn: str) -> int | None:
        nonlocal last
        if last is None or last[:2] != (thread, turn):
            last = (thread, turn, lookup(base, key_file, client, thread, turn))
        return last[2] if last[2] and last[2] > time.time() else None

    with subprocess.Popen([binary, "-c", setting, *args], stdout=subprocess.PIPE) as proc:
        assert proc.stdout is not None
        signal.signal(signal.SIGTERM, lambda *_: proc.terminate())
        try:
            for line in proc.stdout:
                sys.stdout.buffer.write(enrich(line, fetch))
                sys.stdout.buffer.flush()
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(4)
                except subprocess.TimeoutExpired:
                    proc.kill()
        return proc.wait()


if __name__ == "__main__":
    sys.exit(main())
