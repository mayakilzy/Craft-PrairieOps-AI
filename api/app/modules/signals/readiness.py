"""Shared readiness recording + window invalidation (review-01 Task 3).

One lifecycle for readiness observations no matter which endpoint wrote
them: the P02 farm field endpoint (``POST /farm/fields/{id}/readiness``)
and the P03 signals endpoint (``POST /signals/readiness``) both land here.
Both paths invalidate the affected prior window assessments and emit the
same transactional ``farm.readiness.updated`` domain event, so the P04
planner sees one contract.

The event carries a meaningful resource id (the readiness record id) and a
meaningful version (the observation's sequence number for the field) —
never a version derived from the number of invalidated windows.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...clock import as_utc, utcnow
from ..farm.events import emit_domain_event
from ..farm.models import CropReadiness, Field
from .models import WorkWindowAssessment


def mark_field_windows_stale(session: Session, org_id: str, field_id: str, reason: str) -> int:
    """Previous assessments are preserved and marked stale — never silently
    mutated (ENGINES §2.2 step 6, P03-T05). Historical results stay
    traceable; their execution eligibility is gated at read time."""
    rows = list(
        session.scalars(
            select(WorkWindowAssessment).where(
                WorkWindowAssessment.org_id == org_id,
                WorkWindowAssessment.field_id == field_id,
                WorkWindowAssessment.stale.is_(False),
            )
        )
    )
    for row in rows:
        row.stale = True
        row.stale_reason = reason
        row.state_version += 1
    return len(rows)


def mark_org_windows_stale(
    session: Session,
    org_id: str,
    reason: str,
    *,
    include_hypothetical: bool = False,
    rule_id: str | None = None,
) -> int:
    """Invalidate an organization's window assessments after their inputs
    changed (review-01 Task 3): a forecast refresh, a public-signal
    ingestion or a new rule version supersedes the prior assessments.

    Hypothetical scenarios rest on explicit manual assumptions, not on
    signals, so a signal refresh does not invalidate them (a readiness
    change still does — that path uses :func:`mark_field_windows_stale`).
    A new rule version invalidates every assessment produced under that
    rule id, hypotheticals included, because the rule itself changed."""
    query = select(WorkWindowAssessment).where(
        WorkWindowAssessment.org_id == org_id,
        WorkWindowAssessment.stale.is_(False),
    )
    if not include_hypothetical:
        query = query.where(WorkWindowAssessment.provenance != "HYPOTHETICAL")
    if rule_id is not None:
        query = query.where(WorkWindowAssessment.rule_id == rule_id)
    rows = list(session.scalars(query))
    for row in rows:
        row.stale = True
        row.stale_reason = reason
        row.state_version += 1
    return len(rows)


def record_readiness_and_invalidate(
    session: Session,
    *,
    org_id: str,
    field: Field,
    user_id: str,
    status: str,
    moisture_pct: float | None = None,
    notes: str | None = None,
    observed_at: dt.datetime | None = None,
    demo: bool = False,
    source_endpoint: str = "farm",
) -> dict:
    """Record one human-confirmed readiness observation and apply the
    shared lifecycle: create the CropReadiness row, mark the field's prior
    window assessments stale (reason ``readiness_changed``) and emit the
    ``farm.readiness.updated`` event with the record id and observation
    sequence as resource identity. Returns the record, stale count and
    sequence for the caller's response shaping."""
    observed = as_utc(observed_at) if observed_at is not None else utcnow()
    rec = CropReadiness(
        id=f"read-{uuid.uuid4()}",
        field_id=field.id,
        org_id=org_id,
        status=status,
        observed_at=observed,
        moisture_pct=moisture_pct,
        notes=notes,
        confirmed_by_user_id=user_id,
        source="USER_CONFIRMED",
        origin="DERIVED",
        demo=demo,
    )
    session.add(rec)
    session.flush()

    stale_count = mark_field_windows_stale(session, org_id, field.id, "readiness_changed")

    # Meaningful version: this observation's sequence for the field.
    sequence = (
        session.scalar(
            select(func.count(CropReadiness.id)).where(CropReadiness.field_id == field.id)
        )
        or 0
    )
    emit_domain_event(
        session,
        org_id=org_id,
        event_type="farm.readiness.updated",
        resource_type="crop_readiness",
        resource_ref=rec.id,
        resource_version=sequence,
        origin="DERIVED",
        demo=demo,
        payload={
            "field_ref": field.ref,
            "status": status,
            "observed_at": observed.isoformat(),
            "moisture_pct": moisture_pct,
            "stale_windows": stale_count,
            "source_endpoint": source_endpoint,
        },
    )
    return {"record": rec, "stale_count": stale_count, "sequence": sequence}
