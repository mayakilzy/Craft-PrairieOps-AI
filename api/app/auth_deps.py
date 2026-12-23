"""Authentication/authorization dependencies.

Server-side enforcement point: every protected handler resolves its context
through these helpers. Client-sent org/role claims are never trusted; the
active org and role come from the persisted session + membership rows.
Cross-tenant access is denied before any query runs (P01-T02).
"""

from dataclasses import dataclass

from fastapi import Depends, Request

from . import security
from .errors import ApiError
from .modules.governance.models import AppUser, AuthSession, Membership, Organization
from .permissions import permissions_for_role


@dataclass
class AuthContext:
    user: AppUser
    org: Organization
    role: str
    session: AuthSession

    @property
    def permissions(self) -> set[str]:
        return permissions_for_role(self.role)


def _load_context(request: Request) -> AuthContext | None:
    token = request.cookies.get(security.SESSION_COOKIE)
    if not token:
        return None
    factory = request.app.state.session_factory
    with factory() as session:
        row = session.get(AuthSession, security.hash_token(token))
        if row is None or not row.is_valid:
            return None
        user = session.get(AppUser, row.user_id)
        if user is None or not user.is_active:
            return None
        # Demo personas are confined to the demo environment: an existing
        # demo session must not survive when demo mode is turned off
        # (review-01 Task 2/6). Sessions of non-synthetic users (a future
        # production path) are unaffected.
        if not request.app.state.settings.demo_mode and user.origin == "SYNTHETIC":
            return None
        org = session.get(Organization, row.active_org_id)
        # Missing/deleted organization context fails safely: no context.
        if org is None:
            return None
        membership = (
            session.query(Membership)
            .filter(
                Membership.user_id == user.id,
                Membership.org_id == org.id,
                Membership.is_active.is_(True),
            )
            .one_or_none()
        )
        if membership is None:
            return None
        # Detach a stable snapshot; handlers open their own sessions.
        session.expunge_all()
        return AuthContext(user=user, org=org, role=membership.role, session=row)


def get_auth_context(request: Request) -> AuthContext:
    ctx = _load_context(request)
    if ctx is None:
        raise ApiError(401, "session_invalid", "Sign-in required.")
    return ctx


def require_permission(permission: str):
    def _check(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
        check_permission(ctx, permission)
        return ctx

    return _check


def check_permission(ctx: AuthContext, permission: str) -> None:
    """Raise the coded 403 unless the context's role carries the permission."""
    if permission not in ctx.permissions:
        raise ApiError(
            403,
            "forbidden",
            "Your role does not permit this action.",
            details={"permission": permission},
        )


def verify_csrf(request: Request) -> None:
    """Double-submit CSRF check for cookie-authenticated mutations."""
    cookie_token = request.cookies.get(security.CSRF_COOKIE)
    header_token = request.headers.get(security.CSRF_HEADER)
    if not cookie_token or not header_token or cookie_token != header_token:
        raise ApiError(403, "csrf_invalid", "CSRF token missing or invalid.")
