"""Authentication endpoints: sign-in, session, sign-out, org switch.

Session-based cookie auth with server-side session rows, scrypt password
verification, expiry and logout. Demo personas are synthetic users; outside
demo mode their login is disabled (P01-T06).
"""

import datetime as dt

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from ... import clock, security
from ...auth_deps import AuthContext, _load_context, get_auth_context, verify_csrf
from ...errors import ApiError
from ...modules.governance.audit import record_event
from ...modules.governance.models import AppUser, AuthSession, Membership, Organization

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginBody(BaseModel):
    ref: str = Field(min_length=1, max_length=64, description="User ref, e.g. U_FARM_A_OWNER")
    password: str = Field(min_length=1, max_length=200)


class SwitchOrgBody(BaseModel):
    org_id: str = Field(min_length=1, max_length=64)


def _active_memberships(session, user_id: str) -> list[Membership]:
    return list(
        session.scalars(
            select(Membership)
            .where(Membership.user_id == user_id, Membership.is_active.is_(True))
            .order_by(Membership.created_at)
        )
    )


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response) -> dict:
    settings = request.app.state.settings
    factory = request.app.state.session_factory
    with factory() as session:
        user = session.scalar(select(AppUser).where(AppUser.ref == body.ref))
        valid = user is not None and user.is_active and user.password_hash is not None
        if valid and not settings.demo_mode and user.origin == "SYNTHETIC":
            # Demo personas are isolated to the demo environment (P01-T06).
            raise ApiError(
                403,
                "demo_disabled",
                "Demo persona sign-in is disabled outside demo mode.",
            )
        if not valid or not security.verify_password(
            body.password, user.password_hash if valid else ""
        ):
            # Generic error: never reveal whether the account exists.
            raise ApiError(401, "invalid_credentials", "Invalid credentials.")

        memberships = _active_memberships(session, user.id)
        if not memberships:
            raise ApiError(403, "no_active_membership", "This account has no active organization.")
        first = memberships[0]
        org = session.get(Organization, first.org_id)

        token = security.new_session_token()
        expires_at = clock.utcnow() + dt.timedelta(minutes=settings.session_ttl_minutes)
        session.add(
            AuthSession(
                id=security.hash_token(token),
                user_id=user.id,
                active_org_id=org.id,
                expires_at=expires_at,
            )
        )
        record_event(
            session,
            action="auth.login",
            org_id=org.id,
            actor_user_id=user.id,
            target_type="user",
            target_ref=user.ref,
        )
        session.commit()

        response.set_cookie(
            key=security.SESSION_COOKIE,
            value=token,
            httponly=True,
            samesite="lax",
            path="/",
            max_age=settings.session_ttl_minutes * 60,
            secure=settings.cookies_secure,
        )
        response.set_cookie(
            key=security.CSRF_COOKIE,
            value=security.new_csrf_token(),
            httponly=False,
            samesite="lax",
            path="/",
            max_age=settings.session_ttl_minutes * 60,
            secure=settings.cookies_secure,
        )
        return {
            "user": {"ref": user.ref, "display_name": user.display_name},
            "org": {"ref": org.ref, "name": org.display_name, "type": org.org_type},
            "role": first.role,
            "expires_at": expires_at.isoformat(),
        }


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    _: None = Depends(verify_csrf),
) -> dict:
    """Logout is a state-changing authenticated action: CSRF applies, so a
    forged cross-site request cannot end the victim's session (review-01
    Task 6). The session may already be gone/expired — logout stays
    idempotent and still clears the cookies."""
    ctx = _load_context(request)
    response.delete_cookie(security.SESSION_COOKIE, path="/")
    response.delete_cookie(security.CSRF_COOKIE, path="/")
    if ctx is not None:
        factory = request.app.state.session_factory
        with factory() as session:
            row = session.get(AuthSession, ctx.session.id)
            if row is not None and row.revoked_at is None:
                row.revoked_at = clock.utcnow()
                record_event(
                    session,
                    action="auth.logout",
                    org_id=ctx.org.id,
                    actor_user_id=ctx.user.id,
                    target_type="user",
                    target_ref=ctx.user.ref,
                )
                session.commit()
    return {"status": "logged_out"}


@router.get("/me")
def me(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> dict:
    factory = request.app.state.session_factory
    with factory() as session:
        memberships = _active_memberships(session, ctx.user.id)
        items = []
        for membership in memberships:
            org = session.get(Organization, membership.org_id)
            items.append(
                {
                    "org_ref": org.ref,
                    "org_name": org.display_name,
                    "org_type": org.org_type,
                    "role": membership.role,
                    "active": membership.org_id == ctx.org.id,
                }
            )
    return {
        "user": {"ref": ctx.user.ref, "display_name": ctx.user.display_name},
        "org": {"ref": ctx.org.ref, "name": ctx.org.display_name, "type": ctx.org.org_type},
        "role": ctx.role,
        "permissions": sorted(ctx.permissions),
        "memberships": items,
        "session_expires_at": ctx.session.expires_at.isoformat(),
    }


@router.post("/switch-org")
def switch_org(
    body: SwitchOrgBody,
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(get_auth_context),
    _: None = Depends(verify_csrf),
) -> dict:
    factory = request.app.state.session_factory
    with factory() as session:
        target = session.scalar(
            select(Organization).where(
                (Organization.id == body.org_id) | (Organization.ref == body.org_id)
            )
        )
        membership = None
        if target is not None:
            membership = session.scalar(
                select(Membership).where(
                    Membership.user_id == ctx.user.id,
                    Membership.org_id == target.id,
                    Membership.is_active.is_(True),
                )
            )
        if target is None or membership is None:
            record_event(
                session,
                action="auth.switch_org.denied",
                org_id=ctx.org.id,
                actor_user_id=ctx.user.id,
                target_type="organization",
                target_ref=body.org_id,
                details={"reason": "no_membership"},
            )
            session.commit()
            raise ApiError(
                403,
                "forbidden",
                "You are not a member of the requested organization.",
            )
        row = session.get(AuthSession, ctx.session.id)
        row.active_org_id = target.id
        record_event(
            session,
            action="auth.switch_org",
            org_id=target.id,
            actor_user_id=ctx.user.id,
            target_type="organization",
            target_ref=target.ref,
        )
        session.commit()
        return {
            "org": {"ref": target.ref, "name": target.display_name, "type": target.org_type},
            "role": membership.role,
        }
