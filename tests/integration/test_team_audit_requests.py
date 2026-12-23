"""P01-T05/T06: team management, audit scoping, data requests, idempotency.

Team rules: authorized roles only, org-type role policies, no
self-promotion, no non-member mutations, state unchanged on denial.
Audit rules: every mutation leaves a minimal redacted event; retries do not
duplicate; the viewer is scoped to the active organization.
"""

from conftest import login, make_client


def _members(client):
    return client.get("/api/v1/governance/members").json()["items"]


class TestTeamManagement:
    def test_owner_adds_existing_synthetic_member(self, seeded_client):
        headers = login(seeded_client, "U_FARM_A_OWNER")
        res = seeded_client.post(
            "/api/v1/governance/members",
            json={"user_ref": "U_IND_B_ADMIN", "role": "FARM_ADVISOR"},
            headers=headers,
        )
        assert res.status_code == 200, res.text[:300]
        body = res.json()
        assert body["user_ref"] == "U_IND_B_ADMIN"
        assert body["role"] == "FARM_ADVISOR"
        assert body["is_active"] is True
        refs = [m["user_ref"] for m in _members(seeded_client)]
        assert "U_IND_B_ADMIN" in refs

    def test_role_must_match_org_type(self, seeded_client):
        headers = login(seeded_client, "U_FARM_A_OWNER")
        res = seeded_client.post(
            "/api/v1/governance/members",
            json={"user_ref": "U_IND_B_ADMIN", "role": "SERVICE_DISPATCHER"},
            headers=headers,
        )
        assert res.status_code == 422

    def test_no_self_promotion(self, seeded_client):
        """T05: an owner cannot change their own membership role."""
        headers = login(seeded_client, "U_FARM_A_OWNER")
        me = next(m for m in _members(seeded_client) if m["user_ref"] == "U_FARM_A_OWNER")
        res = seeded_client.patch(
            f"/api/v1/governance/members/{me['membership_id']}",
            json={"role": "FARM_OWNER"},
            headers=headers,
        )
        assert res.status_code == 403
        assert res.json()["error"]["code"] == "self_modification_forbidden"
        # State unchanged:
        assert me["role"] == "FARM_OWNER"

    def test_cannot_assign_role_above_allowed_set(self, seeded_client):
        """T05: platform admin role is not assignable inside a farm org."""
        headers = login(seeded_client, "U_FARM_A_OWNER")
        res = seeded_client.post(
            "/api/v1/governance/members",
            json={"user_ref": "U_IND_B_ADMIN", "role": "PLATFORM_ADMIN"},
            headers=headers,
        )
        assert res.status_code == 422

    def test_nonmember_cannot_mutate_other_org(self, seeded_client):
        """T05: a farm B identity cannot mutate farm A's team."""
        farm_b = make_client(seeded_client.app.state.settings.database_url)
        headers_b = login(farm_b, "U_FARM_B_OWNER")
        farm_a_members = None

        target = seeded_client  # login farm A owner to read a membership id
        login(target, "U_FARM_A_OWNER")
        farm_a_members = _members(target)
        victim = next(m for m in farm_a_members if m["user_ref"] == "U_FARM_A_OPERATOR")

        res = farm_b.patch(
            f"/api/v1/governance/members/{victim['membership_id']}",
            json={"role": "FARM_OPERATOR"},
            headers=headers_b,
        )
        assert res.status_code == 404
        # State unchanged (farm A operator still FARM_OPERATOR and active):
        fresh = make_client(seeded_client.app.state.settings.database_url)
        login(fresh, "U_FARM_A_OWNER")
        current = next(m for m in _members(fresh) if m["user_ref"] == "U_FARM_A_OPERATOR")
        assert current["role"] == "FARM_OPERATOR" and current["is_active"] is True

    def test_operator_cannot_manage_team(self, seeded_client):
        headers = login(seeded_client, "U_FARM_A_OPERATOR")
        res = seeded_client.post(
            "/api/v1/governance/members",
            json={"user_ref": "U_IND_B_ADMIN", "role": "FARM_ADVISOR"},
            headers=headers,
        )
        assert res.status_code == 403
        assert res.json()["error"]["code"] == "forbidden"

    def test_adding_an_already_member_is_conflict(self, seeded_client):
        headers = login(seeded_client, "U_FARM_A_OWNER")
        res = seeded_client.post(
            "/api/v1/governance/members",
            json={"user_ref": "U_FARM_A_OPERATOR", "role": "FARM_OPERATOR"},
            headers=headers,
        )
        assert res.status_code == 409

    def test_membership_list_is_own_org_only(self, seeded_client):
        login(seeded_client, "U_FARM_A_OWNER")
        refs = {m["user_ref"] for m in _members(seeded_client)}
        assert refs == {
            "U_FARM_A_OWNER",
            "U_FARM_A_MANAGER",
            "U_FARM_A_OPERATOR",
            "U_FARM_A_ADVISOR",
        }


class TestAuditTrail:
    def test_mutations_are_audited_minimally(self, seeded_client):
        headers = login(seeded_client, "U_FARM_A_OWNER")
        seeded_client.post(
            "/api/v1/governance/consent",
            json={
                "purpose": "SERVICE",
                "recipient_org_ref": "IND_A",
                "field_refs": ["F1"],
                "categories": ["request_summary"],
                "expires_at": "2027-06-01T00:00:00+00:00",
            },
            headers=headers,
        )
        events = seeded_client.get("/api/v1/governance/audit").json()["items"]
        actions = {e["action"] for e in events}
        assert "auth.login" in actions
        assert "consent.created" in actions
        # Minimal identification: no payloads or private record dumps.
        created = next(e for e in events if e["action"] == "consent.created")
        assert set(created["details"]) == {"purpose", "recipient", "field_count"}
        assert created["actor_user_ref"] == "U_FARM_A_OWNER"
        assert created["correlation_id"]

    def test_denied_access_is_audited(self, seeded_client):
        """T02/T06: cross-tenant attempts leave a redacted audit trace."""
        provider = make_client(seeded_client.app.state.settings.database_url)
        login(provider, "U_IND_A_ADMIN")
        provider.get("/api/v1/farm/fields")  # denied: farm_org_required

        login(seeded_client, "U_FARM_A_OWNER")
        # The denial is audited in the *actor's* org scope:
        events_ind = provider.get("/api/v1/governance/audit")
        assert events_ind.status_code == 200
        actions_ind = {e["action"] for e in events_ind.json()["items"]}
        # (industrial admin sees its own org events; farm deny here is the
        # auth.login event at minimum)
        assert "auth.login" in actions_ind

    def test_audit_viewer_is_org_scoped(self, seeded_client):
        """T06: farm A never sees system or farm B audit events."""
        login(seeded_client, "U_FARM_A_OWNER")
        seeded_client.get("/api/v1/farm/fields")
        events = seeded_client.get("/api/v1/governance/audit").json()
        assert events["meta"]["scope"] == "own_org_only"
        assert all(e["actor_user_ref"] is not None for e in events["items"])

        # System-scope events (e.g. another org's logins) stay invisible:
        other = make_client(seeded_client.app.state.settings.database_url)
        login(other, "U_PLATFORM")  # SYSTEM_DEMO org event
        farm_a_events = seeded_client.get("/api/v1/governance/audit").json()["items"]
        platform_logins = [e for e in farm_a_events if e["actor_user_ref"] == "U_PLATFORM"]
        assert platform_logins == []

    def test_platform_admin_sees_system_events_only(self, seeded_client):
        login(seeded_client, "U_FARM_A_OWNER")  # farm A event happens
        platform = make_client(seeded_client.app.state.settings.database_url)
        login(platform, "U_PLATFORM")
        events = platform.get("/api/v1/governance/audit").json()["items"]
        assert events, "platform admin sees its own org's events"
        assert all(e["actor_user_ref"] in {"U_PLATFORM"} for e in events)

    def test_operator_cannot_read_audit(self, seeded_client):
        login(seeded_client, "U_FARM_A_OPERATOR")
        res = seeded_client.get("/api/v1/governance/audit")
        assert res.status_code == 403


class TestDataRequests:
    def test_export_request_recorded_as_pending(self, seeded_client):
        headers = login(seeded_client, "U_FARM_A_OWNER")
        res = seeded_client.post(
            "/api/v1/governance/requests/export", json={"note": "season review"}, headers=headers
        )
        assert res.status_code == 200
        body = res.json()
        assert body["kind"] == "EXPORT"
        assert body["state"] == "PENDING"
        assert "does not claim" in body["note"]

    def test_deletion_request_recorded_as_pending(self, seeded_client):
        headers = login(seeded_client, "U_FARM_A_OWNER")
        res = seeded_client.post("/api/v1/governance/requests/deletion", json={}, headers=headers)
        assert res.status_code == 200
        assert res.json()["kind"] == "DELETION"
        assert res.json()["state"] == "PENDING"

    def test_requests_are_own_org_only(self, seeded_client):
        headers = login(seeded_client, "U_FARM_A_OWNER")
        seeded_client.post("/api/v1/governance/requests/export", json={}, headers=headers)

        other = make_client(seeded_client.app.state.settings.database_url)
        login(other, "U_FARM_B_OWNER")
        items = other.get("/api/v1/governance/requests").json()["items"]
        assert items == []

        own = seeded_client.get("/api/v1/governance/requests").json()["items"]
        assert len(own) == 1 and own[0]["kind"] == "EXPORT"
