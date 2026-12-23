"""Governance endpoints: consent lifecycle, team, audit, data requests.

Server-side enforcement is the rule: the active org and role come from the
session (auth_deps), every query is org-scoped, and cross-tenant access is
denied before any private row is read (specs/DATA_GOVERNANCE.md §2).

Consent model (CONTRACTS §2/§3):
- default deny; SERVICE grants name an explicit recipient; REGIONAL_AGG and
  TRAINING are separate purpose-scoped grants — one never implies another;
- expiry/revocation are enforced at access time, never only in the UI;
- revoke with a stale state_version returns 409 and changes nothing (P01-T05);
- Idempotency-Key retries are scoped to (owner organization, key) — an
  identical retry returns the original grant without duplicating audit
  events, a different payload with the same key conflicts (409), and a
  key reused by another tenant never crosses the tenant boundary
  (review-01 Task 1; enforced by the (owner_org_id, idempotency_key)
  unique index).
"""

import datetime as dt
import json
import uuid

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ... import clock
from ...auth_deps import AuthContext, get_auth_context, require_permission, verify_csrf
from ...errors import ApiError
from ...permissions import role_allowed_in_org_type
from ..farm.models import Field as FarmField
from .audit import idempotent_event_id, record_event
from .models import (
    AppUser,
    AuditEvent,
    ConsentGrant,
    ConsentPurpose,
    DataRequest,
    DataRequestKind,
    Membership,
    Organization,
)

router = APIRouter(prefix="/governance", tags=["governance"])

ALLOWED_SCOPE_CATEGORIES = ("request_summary", "field_summary")
GRANT_TTL_MAX_DAYS = 365


# --------------------------------------------------------------------------
# Consent lifecycle
# --------------------------------------------------------------------------


class ConsentBody(BaseModel):
    purpose: str
    recipient_org_ref: str | None = None
    field_refs: list[str] = Field(min_length=1, max_length=50)
    categories: list[str] = Field(min_length=1, max_length=10)
    expires_at: dt.datetime | None = None
    note: str | None = Field(default=None, max_length=200)


class RevokeBody(BaseModel):
    expected_version: int = Field(ge=1)


def _grant_status(grant: ConsentGrant) -> str:
    now = clock.utcnow()
    if grant.revoked_at is not None:
        return "REVOKED"
    if now < clock.as_utc(grant.effective_at):
        return "PENDING"
    if grant.expires_at is not None and now >= clock.as_utc(grant.expires_at):
        return "EXPIRED"
    return "ACTIVE"


def _grant_payload(
    grant: ConsentGrant, owner: Organization, recipient: Organization | None
) -> dict:
    return {
        "id": grant.id,
        "owner_org": {"ref": owner.ref, "name": owner.display_name},
        "recipient_org": (
            {"ref": recipient.ref, "name": recipient.display_name}
            if recipient is not None
            else None
        ),
        "purpose": grant.purpose,
        "data_scope": json.loads(grant.data_scope_json),
        "effective_at": grant.effective_at.isoformat(),
        "expires_at": grant.expires_at.isoformat() if grant.expires_at else None,
        "revoked_at": grant.revoked_at.isoformat() if grant.revoked_at else None,
        "state_version": grant.state_version,
        "status": _grant_status(grant),
    }


@router.get("/consent")
def list_grants(
    request: Request, ctx: AuthContext = Depends(require_permission("consent.read"))
) -> dict:
    factory = request.app.state.session_factory
    with factory() as session:
        rows = session.execute(
            select(ConsentGrant, Organization)
            .join(Organization, Organization.id == ConsentGrant.owner_org_id)
            .where(ConsentGrant.owner_org_id == ctx.org.id)
            .order_by(ConsentGrant.created_at.desc())
        ).all()
        items = []
        for grant, owner in rows:
            recipient = (
                session.get(Organization, grant.recipient_org_id)
                if grant.recipient_org_id
                else None
            )
            items.append(_grant_payload(grant, owner, recipient))
    return {"items": items, "meta": {"org_ref": ctx.org.ref, "count": len(items)}}


@router.get("/consent/received")
def list_received_grants(
    request: Request,
    ctx: AuthContext = Depends(require_permission("consented.read")),
) -> dict:
    """Grants addressed to the active org — the recipient-side panel.

    Providers discover what was explicitly shared with them here; the data
    itself is only readable through the sanitized projection endpoint.
    """
    factory = request.app.state.session_factory
    with factory() as session:
        rows = session.execute(
            select(ConsentGrant, Organization)
            .join(Organization, Organization.id == ConsentGrant.owner_org_id)
            .where(
                ConsentGrant.recipient_org_id == ctx.org.id,
                ConsentGrant.purpose == ConsentPurpose.SERVICE,
            )
            .order_by(ConsentGrant.created_at.desc())
        ).all()
        items = []
        for grant, owner in rows:
            payload = _grant_payload(grant, owner, session.get(Organization, ctx.org.id))
            payload.pop("items", None)
            if payload["status"] != "ACTIVE":
                # Review-02 Task 2: inactive grants keep only minimal
                # historical metadata — protected field references and
                # scope details are no longer exposed to the recipient.
                payload.pop("data_scope", None)
            items.append(payload)
    return {
        "items": items,
        "meta": {"org_ref": ctx.org.ref, "count": len(items)},
    }


def _scope_fingerprint(
    *,
    purpose: str,
    recipient_org_id: str | None,
    field_refs: list[str],
    categories: list[str],
    expires_at: dt.datetime | None,
) -> str:
    """Canonical fingerprint of a grant's client-specified payload.

    effective_at is server-derived (creation time) and intentionally
    excluded, so a genuine retry a moment later still matches.
    """
    return json.dumps(
        {
            "purpose": purpose,
            "recipient_org_id": recipient_org_id,
            "field_refs": sorted(field_refs),
            "categories": sorted(categories),
            "expires_at": expires_at.isoformat() if expires_at else None,
        },
        sort_keys=True,
    )


def _grant_fingerprint(grant: ConsentGrant) -> str:
    scope = json.loads(grant.data_scope_json)
    expires = grant.expires_at
    return _scope_fingerprint(
        purpose=grant.purpose,
        recipient_org_id=grant.recipient_org_id,
        field_refs=scope.get("field_refs", []),
        categories=scope.get("categories", []),
        expires_at=clock.as_utc(expires) if expires else None,
    )


def _body_fingerprint(body: ConsentBody, recipient_org_id: str | None) -> str:
    expires = clock.as_utc(body.expires_at) if body.expires_at else None
    return _scope_fingerprint(
        purpose=body.purpose,
        recipient_org_id=recipient_org_id,
        field_refs=body.field_refs,
        categories=body.categories,
        expires_at=expires,
    )


def _idempotent_retry_response(session, existing: ConsentGrant, body: ConsentBody) -> dict:
    """Same key + identical payload -> the original grant; else a 409 conflict.

    The fingerprint uses the *request's* resolved recipient, never the
    stored grant's, so a key reuse with a different recipient conflicts.
    """
    body_recipient_id: str | None = None
    if body.purpose == ConsentPurpose.SERVICE and body.recipient_org_ref:
        body_recipient = session.scalar(
            select(Organization).where(Organization.ref == body.recipient_org_ref)
        )
        # An unresolvable recipient can never match a stored grant.
        body_recipient_id = body_recipient.id if body_recipient is not None else "__unresolved__"
    if _grant_fingerprint(existing) != _body_fingerprint(body, body_recipient_id):
        raise ApiError(
            409,
            "idempotency_conflict",
            "This idempotency key was already used with a different request.",
        )
    owner = session.get(Organization, existing.owner_org_id)
    recipient = (
        session.get(Organization, existing.recipient_org_id) if existing.recipient_org_id else None
    )
    return _grant_payload(existing, owner, recipient)


@router.post("/consent")
def create_grant(
    body: ConsentBody,
    request: Request,
    ctx: AuthContext = Depends(require_permission("consent.manage")),
    _: None = Depends(verify_csrf),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    factory = request.app.state.session_factory

    with factory() as session:
        # Idempotent retries are resolved BEFORE any validation (review-02
        # Task 3): a genuine retry of a key scoped to (owner org, key)
        # returns the original grant — even after it expired or was
        # revoked — instead of failing the now-historical expiry check, and
        # a key reuse with a different payload conflicts (409). Another
        # tenant's grant with the same key is invisible here.
        if idempotency_key:
            existing = session.scalar(
                select(ConsentGrant).where(
                    ConsentGrant.owner_org_id == ctx.org.id,
                    ConsentGrant.idempotency_key == idempotency_key,
                )
            )
            if existing is not None:
                return _idempotent_retry_response(session, existing, body)

        if body.purpose not in tuple(p.value for p in ConsentPurpose):
            raise ApiError(422, "validation", "Unknown consent purpose.")
        if body.purpose == ConsentPurpose.SERVICE and not body.recipient_org_ref:
            raise ApiError(
                422, "validation", "A service grant requires an explicit recipient organization."
            )
        if body.purpose != ConsentPurpose.SERVICE and body.recipient_org_ref:
            raise ApiError(
                422,
                "validation",
                "Regional-aggregation and training grants are purpose-scoped "
                "and take no recipient.",
            )
        bad_categories = [c for c in body.categories if c not in ALLOWED_SCOPE_CATEGORIES]
        if bad_categories:
            raise ApiError(422, "validation", f"Unsupported scope categories: {bad_categories}.")
        now = clock.utcnow()
        expires_utc = None
        if body.expires_at is not None:
            if body.expires_at.tzinfo is None:
                raise ApiError(422, "validation", "expires_at must include a timezone (UTC).")
            # Normalized once, before persistence and fingerprinting, so
            # equivalent offsets compare equal and storage is always UTC.
            expires_utc = clock.as_utc(body.expires_at)
            if expires_utc <= now:
                raise ApiError(422, "validation", "expires_at must be in the future.")
            if expires_utc > now + dt.timedelta(days=GRANT_TTL_MAX_DAYS):
                raise ApiError(
                    422,
                    "validation",
                    f"Grants longer than {GRANT_TTL_MAX_DAYS} days are not accepted.",
                )

        recipient = None
        if body.purpose == ConsentPurpose.SERVICE:
            recipient = session.scalar(
                select(Organization).where(Organization.ref == body.recipient_org_ref)
            )
            if recipient is None:
                raise ApiError(404, "not_found", "Recipient organization not found.")
            if recipient.id == ctx.org.id:
                raise ApiError(422, "validation", "The recipient must differ from the owner.")

        # The owner may only share fields it actually owns.
        owned_refs = set(
            session.scalars(select(FarmField.ref).where(FarmField.owner_org_id == ctx.org.id))
        )
        unknown = [ref for ref in body.field_refs if ref not in owned_refs]
        if unknown:
            raise ApiError(
                422,
                "validation",
                "All shared field refs must belong to your organization.",
                details={"unknown_refs": unknown},
            )

        grant = ConsentGrant(
            id=str(uuid.uuid4()),
            owner_org_id=ctx.org.id,
            recipient_org_id=recipient.id if recipient else None,
            purpose=body.purpose,
            data_scope_json=json.dumps(
                {"field_refs": body.field_refs, "categories": body.categories}
            ),
            effective_at=now,
            expires_at=expires_utc,
            state_version=1,
            idempotency_key=idempotency_key,
            created_by_user_id=ctx.user.id,
        )
        session.add(grant)
        record_event(
            session,
            action="consent.created",
            org_id=ctx.org.id,
            actor_user_id=ctx.user.id,
            target_type="consent_grant",
            target_ref=grant.id,
            details={
                "purpose": body.purpose,
                "recipient": recipient.ref if recipient else None,
                "field_count": len(body.field_refs),
            },
            event_id=(
                idempotent_event_id(idempotency_key, "consent.created", ctx.org.id)
                if idempotency_key
                else None
            ),
        )
        try:
            # Flush first: a concurrent retry with the same scoped key hits
            # the unique index here instead of silently duplicating (Task 1).
            session.flush()
        except IntegrityError:
            session.rollback()
            if not idempotency_key:
                raise
            winner = session.scalar(
                select(ConsentGrant).where(
                    ConsentGrant.owner_org_id == ctx.org.id,
                    ConsentGrant.idempotency_key == idempotency_key,
                )
            )
            if winner is None:
                raise
            return _idempotent_retry_response(session, winner, body)
        session.commit()
        owner = session.get(Organization, ctx.org.id)
        return _grant_payload(grant, owner, recipient)


@router.post("/consent/{grant_id}/revoke")
def revoke_grant(
    grant_id: str,
    body: RevokeBody,
    request: Request,
    ctx: AuthContext = Depends(require_permission("consent.manage")),
    _: None = Depends(verify_csrf),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    factory = request.app.state.session_factory
    with factory() as session:
        grant = session.get(ConsentGrant, grant_id)
        if grant is None or grant.owner_org_id != ctx.org.id:
            # No information about other tenants' grants.
            raise ApiError(404, "not_found", "Consent grant not found.")

        def _current_state() -> dict:
            owner = session.get(Organization, grant.owner_org_id)
            recipient = (
                session.get(Organization, grant.recipient_org_id)
                if grant.recipient_org_id
                else None
            )
            return _grant_payload(grant, owner, recipient)

        # True idempotent retry: this key already revoked this grant once
        # (the audit event with the deterministic id exists) — report state.
        if idempotency_key:
            prior_event = session.get(
                AuditEvent,
                idempotent_event_id(idempotency_key, f"consent.revoked:{grant.id}", ctx.org.id),
            )
            if prior_event is not None:
                return _current_state()
        if grant.revoked_at is not None:
            # Already revoked without a matching key: same-version retries
            # are acknowledged (idempotent semantic); stale versions conflict.
            if body.expected_version == grant.state_version:
                return _current_state()
            raise ApiError(
                409,
                "stale_version",
                "The consent grant changed; reload it and retry.",
                details={"current_version": grant.state_version},
            )
        if grant.state_version != body.expected_version:
            raise ApiError(
                409,
                "stale_version",
                "The consent grant changed; reload it and retry.",
                details={"current_version": grant.state_version},
            )
        grant.revoked_at = clock.utcnow()
        grant.state_version += 1
        record_event(
            session,
            action="consent.revoked",
            org_id=ctx.org.id,
            actor_user_id=ctx.user.id,
            target_type="consent_grant",
            target_ref=grant.id,
            details={"state_version": grant.state_version},
            event_id=(
                idempotent_event_id(idempotency_key, f"consent.revoked:{grant.id}", ctx.org.id)
                if idempotency_key
                else None
            ),
        )
        session.commit()
        owner = session.get(Organization, grant.owner_org_id)
        recipient = (
            session.get(Organization, grant.recipient_org_id) if grant.recipient_org_id else None
        )
        return _grant_payload(grant, owner, recipient)


@router.get("/consent/{grant_id}/data")
def consented_data(
    grant_id: str,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    """The scoped, sanitized projection — never a raw farm query.

    Access rules (enforced here, at access time):
    the owner org may inspect what it shares (requires consent.read); the
    named recipient may read it only for SERVICE grants with the
    consented.read permission; anyone else gets a generic 404 that does
    not disclose the grant exists. Expired/revoked/pending grants deny
    authorized parties with a specific code and expose no farm data.

    Category enforcement (review-01 Task 3): the projection carries only
    what the granted categories permit. `request_summary` (service scope)
    exposes the stable field ref, crop and declared area; `field_summary`
    additionally exposes the human-readable field name. Geometry, tenant
    internals and ungranted field refs are never included.
    """
    factory = request.app.state.session_factory
    with factory() as session:
        grant = session.get(ConsentGrant, grant_id)
        if grant is None:
            raise ApiError(404, "not_found", "Consent grant not found.")
        owner = session.get(Organization, grant.owner_org_id)
        recipient = (
            session.get(Organization, grant.recipient_org_id) if grant.recipient_org_id else None
        )
        is_owner = ctx.org.id == grant.owner_org_id and "consent.read" in ctx.permissions
        is_recipient = (
            grant.recipient_org_id is not None
            and ctx.org.id == grant.recipient_org_id
            and grant.purpose == ConsentPurpose.SERVICE
            and "consented.read" in ctx.permissions
        )
        if not (is_owner or is_recipient):
            # The security event is attributed to the OWNER organization, not
            # the caller (review-02 Task 2): the owner gets a useful,
            # redacted probe record ("someone outside tried grant X"),
            # while the caller's own audit log stays identical to the
            # unknown-grant case — a caller with audit.read cannot
            # distinguish "does not exist" from "not yours" through it.
            record_event(
                session,
                action="consent.access.denied",
                org_id=grant.owner_org_id,
                actor_user_id=ctx.user.id,
                target_type="consent_grant",
                target_ref=grant_id,
                details={"reason": "not_authorized_party", "caller_org": ctx.org.ref},
            )
            session.commit()
            # Non-disclosing: no hint that the grant exists at all.
            raise ApiError(404, "not_found", "Consent grant not found.")

        status = _grant_status(grant)
        if status == "REVOKED":
            deny = ("consent_revoked", "This consent grant was revoked.")
        elif status == "EXPIRED":
            deny = ("consent_expired", "This consent grant expired.")
        elif status == "PENDING":
            deny = ("consent_not_effective", "This consent grant is not effective yet.")
        else:
            deny = None
        if deny and not is_owner:
            # An authorized party blocked by lifecycle state: specific code,
            # no farm data.
            record_event(
                session,
                action="consent.access.denied",
                org_id=ctx.org.id,
                actor_user_id=ctx.user.id,
                target_type="consent_grant",
                target_ref=grant_id,
                details={"reason": deny[0]},
            )
            session.commit()
            raise ApiError(403, deny[0], deny[1])
        if deny and is_owner:
            # Owners may inspect their own (inactive) grant without data.
            payload = _grant_payload(grant, owner, recipient)
            payload["items"] = []
            payload["notice"] = "Grant is not active; no shared data is exposed."
            return payload

        scope = json.loads(grant.data_scope_json)
        granted_refs = set(scope.get("field_refs", []))
        categories = set(scope.get("categories", []))
        # Query scoped in SQL: only the owner org's granted field refs.
        fields = (
            list(
                session.scalars(
                    select(FarmField)
                    .where(
                        FarmField.owner_org_id == grant.owner_org_id,
                        FarmField.ref.in_(sorted(granted_refs)),
                    )
                    .order_by(FarmField.ref)
                )
            )
            if granted_refs
            else []
        )
        # Sanitized, category-driven projection (see docstring).
        items = []
        for field in fields:
            item = {
                "field_ref": field.ref,
                "crop": field.crop_code,
                "declared_area_ac": float(field.declared_area_ac),
            }
            if "field_summary" in categories:
                item["name"] = field.name
            items.append(item)
        record_event(
            session,
            action="consent.accessed",
            org_id=ctx.org.id,
            actor_user_id=ctx.user.id,
            target_type="consent_grant",
            target_ref=grant_id,
            details={
                "items_exposed": len(items),
                "as_owner": is_owner,
                "categories": sorted(categories),
            },
        )
        session.commit()
        payload = _grant_payload(grant, owner, recipient)
        payload["items"] = items
        return payload


# --------------------------------------------------------------------------
# Team management (authorized, synthetic members only)
# --------------------------------------------------------------------------


class MemberBody(BaseModel):
    user_ref: str = Field(min_length=1, max_length=64)
    role: str = Field(min_length=1, max_length=64)


class MemberPatchBody(BaseModel):
    role: str | None = None
    is_active: bool | None = None


@router.get("/members")
def list_members(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> dict:
    factory = request.app.state.session_factory
    with factory() as session:
        rows = session.execute(
            select(Membership, AppUser)
            .join(AppUser, AppUser.id == Membership.user_id)
            .where(Membership.org_id == ctx.org.id)
            .order_by(Membership.created_at)
        ).all()
        items = [
            {
                "membership_id": membership.id,
                "user_ref": user.ref,
                "display_name": user.display_name,
                "role": membership.role,
                "is_active": membership.is_active,
            }
            for membership, user in rows
        ]
    return {"items": items, "meta": {"org_ref": ctx.org.ref, "count": len(items)}}


@router.post("/members")
def add_member(
    body: MemberBody,
    request: Request,
    ctx: AuthContext = Depends(require_permission("team.manage")),
    _: None = Depends(verify_csrf),
) -> dict:
    """Add an existing synthetic user to the active org (no invitations)."""
    factory = request.app.state.session_factory
    with factory() as session:
        user = session.scalar(select(AppUser).where(AppUser.ref == body.user_ref))
        if user is None or not user.is_active:
            raise ApiError(404, "not_found", "User not found.")
        if user.id == ctx.user.id:
            raise ApiError(403, "self_modification_forbidden", "You cannot add yourself.")
        if not role_allowed_in_org_type(body.role, ctx.org.org_type):
            raise ApiError(
                422,
                "validation",
                f"Role '{body.role}' is not allowed in a {ctx.org.org_type} organization.",
            )
        existing = session.scalar(
            select(Membership).where(Membership.user_id == user.id, Membership.org_id == ctx.org.id)
        )
        if existing is not None:
            raise ApiError(409, "already_member", "This user is already a member.")
        membership = Membership(
            id=str(uuid.uuid4()),
            user_id=user.id,
            org_id=ctx.org.id,
            role=body.role,
            is_active=True,
            origin="SYNTHETIC",
        )
        session.add(membership)
        record_event(
            session,
            action="team.member.added",
            org_id=ctx.org.id,
            actor_user_id=ctx.user.id,
            target_type="membership",
            target_ref=membership.id,
            details={"user_ref": user.ref, "role": body.role},
        )
        session.commit()
        return {
            "membership_id": membership.id,
            "user_ref": user.ref,
            "role": membership.role,
            "is_active": membership.is_active,
        }


@router.patch("/members/{membership_id}")
def update_member(
    membership_id: str,
    body: MemberPatchBody,
    request: Request,
    ctx: AuthContext = Depends(require_permission("team.manage")),
    _: None = Depends(verify_csrf),
) -> dict:
    factory = request.app.state.session_factory
    with factory() as session:
        membership = session.get(Membership, membership_id)
        if membership is None or membership.org_id != ctx.org.id:
            raise ApiError(404, "not_found", "Membership not found.")
        if membership.user_id == ctx.user.id:
            raise ApiError(
                403, "self_modification_forbidden", "You cannot change your own membership."
            )
        if body.role is not None:
            if not role_allowed_in_org_type(body.role, ctx.org.org_type):
                raise ApiError(
                    422,
                    "validation",
                    f"Role '{body.role}' is not allowed in a {ctx.org.org_type} organization.",
                )
            membership.role = body.role
        if body.is_active is not None:
            membership.is_active = body.is_active
        record_event(
            session,
            action="team.member.updated",
            org_id=ctx.org.id,
            actor_user_id=ctx.user.id,
            target_type="membership",
            target_ref=membership.id,
            details={"role": membership.role, "is_active": membership.is_active},
        )
        session.commit()
        return {
            "membership_id": membership.id,
            "role": membership.role,
            "is_active": membership.is_active,
        }


# --------------------------------------------------------------------------
# Audit (scoped read) and data requests
# --------------------------------------------------------------------------


@router.get("/audit")
def list_audit(
    request: Request,
    ctx: AuthContext = Depends(require_permission("audit.read")),
    limit: int = 50,
) -> dict:
    if limit < 1 or limit > 200:
        raise ApiError(422, "validation", "limit must be between 1 and 200.")
    factory = request.app.state.session_factory
    with factory() as session:
        rows = session.execute(
            select(AuditEvent, AppUser)
            .outerjoin(AppUser, AppUser.id == AuditEvent.actor_user_id)
            .where(AuditEvent.org_id == ctx.org.id)
            .order_by(AuditEvent.occurred_at.desc(), AuditEvent.event_id)
            .limit(limit)
        ).all()
        items = [
            {
                "action": event.action,
                "occurred_at": event.occurred_at.isoformat(),
                "actor_user_ref": user.ref if user else None,
                "target_type": event.target_type,
                "target_ref": event.target_ref,
                "correlation_id": event.correlation_id,
                "details": json.loads(event.details_json),
            }
            for event, user in rows
        ]
    return {
        "items": items,
        "meta": {"org_ref": ctx.org.ref, "count": len(items), "scope": "own_org_only"},
    }


class RequestBody(BaseModel):
    note: str | None = Field(default=None, max_length=500)


@router.post("/requests/export")
def create_export_request(
    body: RequestBody,
    request: Request,
    ctx: AuthContext = Depends(require_permission("requests.create")),
    _: None = Depends(verify_csrf),
) -> dict:
    return _create_data_request(request, ctx, DataRequestKind.EXPORT, body.note)


@router.post("/requests/deletion")
def create_deletion_request(
    body: RequestBody,
    request: Request,
    ctx: AuthContext = Depends(require_permission("requests.create")),
    _: None = Depends(verify_csrf),
) -> dict:
    return _create_data_request(request, ctx, DataRequestKind.DELETION, body.note)


def _create_data_request(
    request: Request, ctx: AuthContext, kind: DataRequestKind, note: str | None
) -> dict:
    """Record a PENDING request — explicitly not a claim of erasure/export."""
    factory = request.app.state.session_factory
    with factory() as session:
        row = DataRequest(
            id=str(uuid.uuid4()),
            org_id=ctx.org.id,
            kind=kind.value,
            state="PENDING",
            requested_by_user_id=ctx.user.id,
            note=note,
        )
        session.add(row)
        record_event(
            session,
            action="data_request.recorded",
            org_id=ctx.org.id,
            actor_user_id=ctx.user.id,
            target_type="data_request",
            target_ref=row.id,
            details={"kind": kind.value, "state": "PENDING"},
        )
        session.commit()
        return {
            "id": row.id,
            "kind": row.kind,
            "state": row.state,
            "requested_at": row.created_at.isoformat(),
            "note": (
                "Request recorded as PENDING. This records the owner's intent; it does "
                "not claim that export or deletion has been performed."
            ),
        }


@router.get("/requests")
def list_requests(
    request: Request,
    ctx: AuthContext = Depends(require_permission("requests.read")),
) -> dict:
    factory = request.app.state.session_factory
    with factory() as session:
        rows = list(
            session.scalars(
                select(DataRequest)
                .where(DataRequest.org_id == ctx.org.id)
                .order_by(DataRequest.created_at.desc())
            )
        )
        items = [
            {
                "id": row.id,
                "kind": row.kind,
                "state": row.state,
                "requested_at": row.created_at.isoformat(),
                "note": row.note,
            }
            for row in rows
        ]
    return {"items": items, "meta": {"org_ref": ctx.org.ref, "count": len(items)}}
