"""Domain change events for the farm twin (CONTRACTS.md §5).

Emitted transactionally with the data change that caused them, org-scoped
with a minimal typed payload — no cross-org data and no private detail.
P04's planner will consume them; P02 only records them.
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy.orm import Session

from ...clock import utcnow
from .models import DomainEvent

SCHEMA_VERSION = 1


def emit_domain_event(
    session: Session,
    *,
    org_id: str,
    event_type: str,
    resource_type: str,
    resource_ref: str,
    resource_version: int = 1,
    payload: dict | None = None,
    origin: str = "SYNTHETIC",
    demo: bool = True,
) -> DomainEvent:
    """Append one event envelope; the caller's transaction commits it with
    the domain change (store once, idempotently — the event id is generated
    per emission and consumers dedupe on id/version).

    ``origin``/``demo`` label what caused the event so real data (e.g.
    manually ingested public signals) is not unconditionally marked
    SYNTHETIC/disposable (review-01 Task 3)."""
    event = DomainEvent(
        event_id=str(uuid.uuid4()),
        event_type=event_type,
        schema_version=SCHEMA_VERSION,
        org_id=org_id,
        occurred_at=utcnow(),
        correlation_id=str(uuid.uuid4()),
        resource_type=resource_type,
        resource_ref=resource_ref,
        resource_version=resource_version,
        payload_json=json.dumps(payload or {}, sort_keys=True),
        demo=demo,
        origin=origin,
    )
    session.add(event)
    return event
