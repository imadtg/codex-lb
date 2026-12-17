"""Bounded, content-free continuity decisions shared across proxy layers."""

from __future__ import annotations

import logging
import os
from hashlib import sha256

from app.core.clock import REAL_CLOCK, Clock
from app.core.utils.request_id import get_request_id, get_request_scope_id

logger = logging.getLogger("app.modules.proxy.continuity")


def _emit(message: str, *args: str | int | float | bool | None, clock: Clock = REAL_CLOCK) -> None:
    """Attach wall and monotonic clocks so ordering survives wall-clock adjustments."""
    if logger.isEnabledFor(logging.INFO):
        logger.info(
            "observed_at_ns=%s monotonic_ns=%s process=%s " + message,
            int(clock.time() * 1_000_000_000),
            int(clock.monotonic() * 1_000_000_000),
            os.getpid(),
            *args,
        )


def correlation_hash(value: str | None) -> str | None:
    """Match existing continuity identifier hashing without logging raw tokens."""
    return f"sha256:{sha256(value.encode()).hexdigest()[:12]}" if value else None


DECISION_STAGES = frozenset(
    [
        "account_handoff",
        "durable_context_proof",
        "http_ingress",
        "payload_portability",
        "quota_handoff",
        "retry_body",
    ]
)
DECISION_REASONS = frozenset(
    [
        "accepted",
        "account_owned_file",
        "account_scoped_input",
        "agent_message_content",
        "agent_message_fields",
        "agent_message_metadata",
        "agent_message_routing",
        "already_replayed",
        "client_anchored",
        "client_metadata",
        "client_unanchored",
        "context_proven",
        "conversation_bound",
        "explicit_turn_state",
        "fenced_replay_eligible",
        "file_bound",
        "input_content_shape",
        "input_heartbeat_before_tool_settlement",
        "input_item_not_object",
        "input_item_type",
        "input_metadata",
        "input_not_list",
        "input_response_owned_id",
        "input_shape",
        "input_tool_call_invalid_or_duplicate",
        "input_tool_output_unmatched_or_invalid",
        "input_type_invalid",
        "input_unknown_fields",
        "input_unsettled_tool_calls",
        "not_full_resend",
        "operation_fence_missing",
        "operation_unregistered",
        "other_requests_pending",
        "output_started",
        "plaintext_replay_eligible",
        "portable_context_unproven",
        "prefix_mismatch",
        "previous_response_bound",
        "projection_rejected",
        "prompt_bound",
        "reasoning_controls",
        "retained_output_unproven",
        "stored_proof_missing",
        "text_controls",
        "tool_choice",
        "tool_declarations",
        "tool_lifecycle_or_item_fields",
        "unknown_payload_field",
        "verified_projection_retained",
    ]
)


def record_continuity_decision(
    *,
    stage: str,
    reason: str,
    input_count: int | None = None,
    stored_count: int | None = None,
    fingerprint_present: bool | None = None,
    manifest_present: bool | None = None,
) -> None:
    """Emit only implementation-defined reasons and scalar proof facts."""
    stage = stage if stage in DECISION_STAGES else "unknown"
    reason = reason if reason in DECISION_REASONS else "unknown"
    _emit(
        "continuity_decision version=1 request=%s scope=%s stage=%s reason=%s "
        "input_count=%s stored_count=%s fingerprint_present=%s manifest_present=%s",
        correlation_hash(get_request_id()),
        correlation_hash(get_request_scope_id()),
        stage,
        reason,
        input_count,
        stored_count,
        fingerprint_present,
        manifest_present,
    )


def record_selection_decision(
    *,
    selected_account_id: str | None,
    required_account_id: str | None,
    model: str | None,
    error_code: str | None,
    candidate_count: int,
    excluded_count: int,
    owner_restricted: bool,
) -> None:
    """Record the selector result; candidate count is not a quota-eligible count."""
    _emit(
        "continuity_selection version=1 request=%s scope=%s selected=%s required=%s "
        "model=%s outcome=%s error_code=%s candidates=%s excluded=%s owner_restricted=%s",
        correlation_hash(get_request_id()),
        correlation_hash(get_request_scope_id()),
        correlation_hash(selected_account_id),
        correlation_hash(required_account_id),
        correlation_hash(model),
        "selected" if selected_account_id else "unavailable",
        error_code
        if error_code
        in {
            "hard_affinity_owner_excluded",
            "hard_affinity_saturated",
            "continuity_owner_unavailable",
            "continuity_owner_policy_conflict",
            "usage_limit_reached",
            "conversation_owner_unavailable",
            "continuity_owner_conflict",
        }
        else correlation_hash(error_code),
        candidate_count,
        excluded_count,
        owner_restricted,
    )
