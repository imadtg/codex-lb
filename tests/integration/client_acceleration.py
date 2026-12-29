"""Opt-in fixtures for the isolated packaged client verifier."""

import json
import os
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from scripts.verify_continuity import FINAL_SWEEP_SECONDS


def advance_when_armed(
    db: sqlite3.Connection, thread: str, failed: str, reset: float, timeout: float, *, opening: float
) -> int:
    """Do not skip startup, the first recovery sweep or the final sweep."""
    while time.time() < reset - FINAL_SWEEP_SECONDS and time.monotonic() < timeout:
        row = db.execute(
            "SELECT payload_json FROM orchestration_v2_projection_threads WHERE thread_id=?", (thread,)
        ).fetchone()
        recovery = json.loads(row[0]).get("limitRecovery") or {}
        if recovery.get("autoResume") and recovery.get("runId") == failed and time.time() >= opening:
            assert datetime.fromisoformat(recovery["resetAt"]).timestamp() == reset
            return advance(reset)
        time.sleep(0.2)
    return 0


def advance(deadline: float) -> int:
    """Leave the boundary to T3. Never change a timer, reset or pending command."""
    path = Path(os.environ["FAKETIME_TIMESTAMP_FILE"])
    before = time.time()
    skipped = max(0, int(deadline - before - FINAL_SWEEP_SECONDS))
    if skipped:
        offset = int(path.read_text())
        start = time.monotonic()
        pending = path.with_suffix(".next")
        pending.write_text(f"+{offset + skipped}\n")
        pending.replace(path)
        drift = time.time() - before - (time.monotonic() - start)
        assert abs(drift - skipped) < 0.5, "wall clock did not advance independently"
    return skipped


class ProjectSnapshot:
    """Keep only a SQLite backup. Project registration contains the absolute project path."""

    def __init__(self, directory: Path):
        self.home = directory / "home"
        self.template: bytes | None = None

    def capture(self, database: Path) -> None:
        with (
            closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as src,
            closing(sqlite3.connect(":memory:")) as dst,
        ):
            src.backup(dst)
            assert dst.execute("PRAGMA quick_check").fetchall() == [("ok",)]
            assert not dst.execute("SELECT 1 FROM orchestration_v2_projection_runs LIMIT 1").fetchone()
            assert not dst.execute("SELECT 1 FROM orchestration_v2_projection_threads LIMIT 1").fetchone()

            self.template = dst.serialize()

    def prepare(self) -> bool:
        if self.home.exists():
            shutil.rmtree(self.home)
        self.home.mkdir()
        if self.template is None:
            return False
        directory = self.home / "server" / "userdata"
        directory.mkdir(parents=True)
        (directory / "statev2.sqlite").write_bytes(self.template)
        return True


class ClientBatch:
    """One serial batch. Keep at most one server or one stopped synthetic prefix."""

    def __init__(self, directory: Path):
        from contextlib import ExitStack

        self.home = directory / "client"
        self.store = directory / "completed"
        self.stack = ExitStack()
        self.port = 0
        self.listener = None
        self.thread_ids: set[str] = set()
        self.prefix = None
        self.requests = []
        self.marker = ""
        self.failed = False

    def close(self):
        self.stack.close()
        self.port = 0

    def begin(self, plan):
        import secrets

        assert not self.failed, "discard batch after a failed client"
        self.requests = []
        key = (plan.tool, plan.warmups)
        # Restoring a stopped session changes the lifecycle. Only substitute it
        # where a real server restart was already part of the schedule.
        if plan.restart == "before" and self.prefix and self.prefix[0] == key:
            self.close()
            shutil.rmtree(self.home)
            shutil.copytree(self.store, self.home)
            _, self.marker, tid, requests = self.prefix
            return tid, requests
        self.marker = secrets.token_hex(12)
        if plan.restart or not self.port:
            self.close()
            if self.home.exists():
                shutil.rmtree(self.home)
            self.home.mkdir()
        return None, ()

    def capture(self, plan, tid: str):
        assert not self.port and len(self.requests) == 1 + plan.warmups + int(plan.tool)
        self.prefix = None
        if self.store.exists():
            shutil.rmtree(self.store)
        state = self.home / "server/userdata"
        dest = self.store / "server/userdata"
        dest.mkdir(parents=True)
        source = (state / "statev2.sqlite").as_uri() + "?mode=ro"
        with (
            closing(sqlite3.connect(source, uri=True)) as db,
            closing(sqlite3.connect(dest / "statev2.sqlite")) as copy,
        ):
            db.backup(copy)
            assert copy.execute("PRAGMA quick_check").fetchall() == [("ok",)]
            runs = copy.execute(
                "SELECT thread_id, json_extract(payload_json, '$.status') FROM orchestration_v2_projection_runs"
            ).fetchall()
            assert runs == [(tid, "completed")] * (1 + plan.warmups)
        shutil.copyfile(state / "environment-id", dest / "environment-id")
        # The stopped native Codex store owns the rollout and thread index.
        # Never copy runtime sockets, provider credentials or the old endpoint.
        codex = self.home / ".codex"
        target = self.store / ".codex"
        shutil.copytree(codex / "sessions", target / "sessions", symlinks=True)
        assert not any(p.is_symlink() for p in target.rglob("*"))
        for path in codex.glob("state_*.sqlite*"):
            if not path.name.endswith("-shm"):
                shutil.copyfile(path, target / path.name)
        self.prefix = ((plan.tool, plan.warmups), self.marker, tid, tuple(self.requests))
