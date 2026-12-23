"""Unit tests for security primitives, the permission matrix and the clock."""

import datetime as dt

from api.app import clock, security
from api.app.permissions import (
    ORG_TYPE_ROLES,
    ROLE_PERMISSIONS,
    permissions_for_role,
    role_allowed_in_org_type,
)


class TestPasswordHashing:
    def test_roundtrip(self):
        stored = security.hash_password("demo-secret")
        assert stored.startswith("scrypt$")
        assert security.verify_password("demo-secret", stored)

    def test_wrong_password_fails(self):
        stored = security.hash_password("demo-secret")
        assert not security.verify_password("demo-U_FARM_A_OWNER", stored)

    def test_salt_is_per_user(self):
        assert security.hash_password("x") != security.hash_password("x")

    def test_malformed_hash_fails_closed(self):
        assert not security.verify_password("x", "not-a-hash")
        assert not security.verify_password("x", "scrypt$1$1$1$zz$nothex")


class TestSessionTokens:
    def test_token_hash_is_stable_and_short(self):
        token = security.new_session_token()
        digest = security.hash_token(token)
        assert len(digest) == 64 and digest != token
        assert security.hash_token(token) == digest


class TestPermissionMatrix:
    def test_farm_owner_can_manage_consent_and_team(self):
        perms = permissions_for_role("FARM_OWNER")
        assert {
            "farm.read",
            "farm.export",
            "consent.manage",
            "consent.read",
            "team.manage",
            "audit.read",
        } <= perms

    def test_operator_is_least_privilege(self):
        # P03: operators may READ weather signals and windows (they work
        # them) but cannot refresh sources, confirm readiness or evaluate.
        assert permissions_for_role("FARM_OPERATOR") == {
            "farm.read",
            "signals.read",
            "demo.login",
        }

    def test_platform_admin_has_no_universal_farm_read(self):
        """P01-T02: administrators get no implicit access to farm records."""
        assert "farm.read" not in permissions_for_role("PLATFORM_ADMIN")
        assert "consented.read" not in permissions_for_role("PLATFORM_ADMIN")

    def test_provider_roles_can_read_consented_projections(self):
        assert "consented.read" in permissions_for_role("SERVICE_DISPATCHER")
        assert "consented.read" in permissions_for_role("INDUSTRIAL_ADMIN")

    def test_unknown_role_has_nothing(self):
        assert permissions_for_role("SUPERUSER") == set()

    def test_every_declared_role_exists_in_org_type_roles(self):
        for role in ROLE_PERMISSIONS:
            assert any(role in allowed for allowed in ORG_TYPE_ROLES.values()), role

    def test_role_policy_matches_org_type(self):
        assert role_allowed_in_org_type("FARM_OWNER", "FARM")
        assert not role_allowed_in_org_type("FARM_OWNER", "INDUSTRIAL")
        assert not role_allowed_in_org_type("PLATFORM_ADMIN", "FARM")


class TestClock:
    def test_utcnow_is_aware(self):
        assert clock.utcnow().tzinfo is not None

    def test_override_changes_now(self):
        future = dt.datetime(2031, 1, 1, tzinfo=dt.UTC)
        clock.set_now(future)
        try:
            assert clock.utcnow() == future
        finally:
            clock.clear()
        assert clock.utcnow() != future

    def test_set_now_rejects_naive(self):
        import pytest

        with pytest.raises(ValueError):
            clock.set_now(dt.datetime(2031, 1, 1))

    def test_as_utc_coerces_naive(self):
        naive = dt.datetime(2026, 12, 22, 12, 0)
        assert clock.as_utc(naive).tzinfo is not None
        assert clock.as_utc(clock.utcnow()).tzinfo is not None
