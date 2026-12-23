"""Idempotent audit-event recording (CONTRACTS §5).

Events are written in the caller's transaction; a repeated event_id is a
no-op, which makes retry-safe mutations possible. Only minimal, redacted
details are stored — never payloads or private record dumps.
"""

import hashlib
import json
import uuid

from sqlalchemy.orm import Session

from ...logging_setup import correlation_id
from .models import AuditEvent


def record_event(
    session: Session,
    *,
    action: str,
    org_id: str,
    actor_user_id: str | None = None,
    target_type: str | None = None,
    target_ref: str | None = None,
    details: dict | None = None,
    event_id: str | None = None,
    correlation: str | None = None,
) -> AuditEvent:
    """Insert an audit event; identical event_id returns the stored row."""
    if event_id is None:
        event_id = uuid.uuid4().hex
    existing = session.get(AuditEvent, event_id)
    if existing is not None:
        return existing
    event = AuditEvent(
        event_id=event_id,
        actor_user_id=actor_user_id,
        org_id=org_id,
        action=action,
        target_type=target_type,
        target_ref=target_ref,
        correlation_id=correlation or correlation_id()[:32],
        details_json=json.dumps(details or {}, default=str),
    )
    session.add(event)
    return event


def idempotent_event_id(key: str, action: str, org_id: str) -> str:
    """Deterministic event id, scoped to (key, action, organization).

    The org scope is part of the id so the same key reused by different
    tenants never collides — one tenant's retry can never suppress or
    reveal another tenant's audit event.
    """
    return hashlib.sha256(f"{key}:{action}:{org_id}".encode()).hexdigest()[:48]
