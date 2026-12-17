"""Remember rejected reasoning digests for bounded HTTP bridge recovery.

A rejection identifies the request, not the failed item. Compaction can be the
only remaining copy of earlier turns, so it is never eligible for omission.
Only hashes of reasoning ciphertext are kept, in process memory.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from collections.abc import Mapping

from app.core.clock import REAL_CLOCK, Clock
from app.core.types import JsonValue

INVALID_ENCRYPTED_CONTENT_CODE = "invalid_encrypted_content"
_TTL_SECONDS = 24 * 60 * 60.0
_MAX_ENTRIES = 50_000

_lock = threading.Lock()
_rejected: OrderedDict[str, float] = OrderedDict()


def _digest(ciphertext: str) -> str:
    return hashlib.sha256(ciphertext.encode("utf-8")).hexdigest()


def _event_error(event_type: str | None, payload: Mapping[str, JsonValue] | None) -> Mapping[str, JsonValue] | None:
    if payload is None:
        return None
    if event_type == "error":
        error = payload.get("error")
    elif event_type == "response.failed":
        response = payload.get("response")
        error = response.get("error") if isinstance(response, dict) else None
    else:
        return None
    return error if isinstance(error, dict) else None


def is_invalid_encrypted_content_event(event_type: str | None, payload: Mapping[str, JsonValue] | None) -> bool:
    """Return whether an upstream terminal event rejects request ciphertext."""
    error = _event_error(event_type, payload)
    if error is None:
        return False
    code = error.get("code")
    if isinstance(code, str) and code.strip().lower() == INVALID_ENCRYPTED_CONTENT_CODE:
        return True
    message = error.get("message")
    if not isinstance(message, str):
        return False
    lowered = message.lower()
    return "encrypted content" in lowered and (
        "could not be verified" in lowered or "could not be decrypted" in lowered
    )


def _load(text: str | None) -> dict[str, JsonValue] | None:
    if not text or '"encrypted_content"' not in text:
        return None
    try:
        body = json.loads(text)
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def _input_items(body: dict[str, JsonValue] | None) -> list[JsonValue]:
    if body is None:
        return []
    value = body.get("input")
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return [value]
    return []


def _ciphertext(item: JsonValue) -> str | None:
    if not isinstance(item, dict):
        return None
    if item.get("type") != "reasoning":
        return None
    value = item.get("encrypted_content")
    return value if isinstance(value, str) and value else None


def record_rejected(*texts: str | None, clock: Clock = REAL_CLOCK) -> int:
    """Remember reasoning ciphertext in the given request bodies."""
    digests = {
        _digest(ciphertext)
        for text in texts
        for item in _input_items(_load(text))
        if (ciphertext := _ciphertext(item)) is not None
    }
    if not digests:
        return 0
    expires_at = clock.monotonic() + _TTL_SECONDS
    with _lock:
        for digest in digests:
            _rejected[digest] = expires_at
            _rejected.move_to_end(digest)
        while len(_rejected) > _MAX_ENTRIES:
            _rejected.popitem(last=False)
    return len(digests)


def _is_rejected_locked(digest: str, now: float) -> bool:
    expires_at = _rejected.get(digest)
    if expires_at is None:
        return False
    if expires_at <= now:
        del _rejected[digest]
        return False
    return True


def strip_rejected(text: str, *, clock: Clock = REAL_CLOCK) -> tuple[str, int]:
    """Drop reasoning items carrying previously rejected ciphertext.

    Returns the body and the number of dropped items. The body is returned
    unchanged, byte for byte, when nothing matches.
    """
    if not _rejected:
        return text, 0
    body = _load(text)
    items = _input_items(body)
    if body is None or not items:
        return text, 0
    now = clock.monotonic()
    with _lock:
        dropped = {
            index
            for index, item in enumerate(items)
            if (ciphertext := _ciphertext(item)) is not None and _is_rejected_locked(_digest(ciphertext), now)
        }
    if not dropped:
        return text, 0
    body["input"] = [item for index, item in enumerate(items) if index not in dropped]
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")), len(dropped)


def reset() -> None:
    """Forget every recorded digest (tests and process-local resets)."""
    with _lock:
        _rejected.clear()
