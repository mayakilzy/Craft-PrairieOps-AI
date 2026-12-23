"""P01-T03/T04/T05: the consent lifecycle — grant, scope, expiry, revoke, versions.

The consented data view is the only path by which a provider sees farm
data, and it exposes the minimum sanitized projection, never the raw twin.
"""

import pytest
from conftest import login, make_client


@pytest.fixture
def farm_a(seeded_client):
    login(seeded_client, "U_FARM_A_OWNER")
    return seeded_client


@pytest.fixture
def farm_a_headers(farm_a):
    return login(farm_a, "U_FARM_A_OWNER")


def _grant_body(**overrides):
    body = {
        "purpose": "SERVICE",
        "recipient_org_ref": "IND_A",
        "field_refs": ["F1"],
        "categories": ["request_summary"],
        "expires_at": "2027-06-01T00:00:00+00:00",
    }
    body.update(overrides)
    return body


def _create(farm_a, farm_a_headers, idempotency_key=None, **overrides):
    headers = dict(farm_a_headers)
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return farm_a.post(
        "/api/v1/governance/consent",
        json=_grant_body(**overrides),
        headers=headers,
    )


def _provider_client(farm_a, ref="U_IND_A_DISPATCH"):
    client = make_client(farm_a.app.state.settings.database_url)
    login(client, ref)
    return client


class TestCreateGrant:
    def test_owner_creates_scoped_service_grant(self, farm_a, farm_a_headers):
        res = _create(farm_a, farm_a_headers)
        assert res.status_code == 200, res.text[:300]
        body = res.json()
        assert body["purpose"] == "SERVICE"
        assert body["recipient_org"]["ref"] == "IND_A"
        assert body["data_scope"]["field_refs"] == ["F1"]
        assert body["state_version"] == 1
        assert body["status"] == "ACTIVE"

    def test_service_grant_requires_recipient(self, farm_a, farm_a_headers):
        res = _create(farm_a, farm_a_headers, recipient_org_ref=None)
        assert res.status_code == 422

    def test_aggregate_and_training_are_separate_purposes(self, farm_a, farm_a_headers):
        res = _create(
            farm_a,
            farm_a_headers,
            purpose="REGIONAL_AGG",
            recipient_org_ref=None,
            expires_at=None,
        )
        assert res.status_code == 200
        assert res.json()["purpose"] == "REGIONAL_AGG"
        assert res.json()["recipient_org"] is None

        res = _create(
            farm_a,
            farm_a_headers,
            purpose="TRAINING",
            recipient_org_ref=None,
            expires_at=None,
        )
        assert res.status_code == 200
        assert res.json()["purpose"] == "TRAINING"

    def test_cannot_share_fields_you_do_not_own(self, farm_a, farm_a_headers):
        res = _create(farm_a, farm_a_headers, field_refs=["FB1"])
        assert res.status_code == 422
        assert "unknown_refs" in res.json()["error"]["details"]

    def test_unknown_recipient_is_generic_404(self, farm_a, farm_a_headers):
        res = _create(farm_a, farm_a_headers, recipient_org_ref="IND_NOPE")
        assert res.status_code == 404
        assert res.json()["error"]["code"] == "not_found"

    def test_expiry_must_be_future(self, farm_a, farm_a_headers):
        res = _create(farm_a, farm_a_headers, expires_at="2020-01-01T00:00:00+00:00")
        assert res.status_code == 422

    def test_manager_role_may_also_grant(self, seeded_client):
        headers = login(seeded_client, "U_FARM_A_MANAGER")
        res = seeded_client.post("/api/v1/governance/consent", json=_grant_body(), headers=headers)
        assert res.status_code == 200

    def test_operator_role_may_not_grant(self, seeded_client):
        headers = login(seeded_client, "U_FARM_A_OPERATOR")
        res = seeded_client.post("/api/v1/governance/consent", json=_grant_body(), headers=headers)
        assert res.status_code == 403

    def test_create_is_idempotent_by_key(self, farm_a, farm_a_headers):
        """T06-style: retrying with the same key returns the original grant."""
        first = _create(farm_a, farm_a_headers, idempotency_key="grant-once")
        assert first.status_code == 200
        again = _create(farm_a, farm_a_headers, idempotency_key="grant-once")
        assert again.status_code == 200
        assert first.json()["id"] == again.json()["id"]
        # And the own-org list contains exactly one such grant:
        grants = farm_a.get("/api/v1/governance/consent").json()["items"]
        assert len([g for g in grants if g["purpose"] == "SERVICE"]) == 1


class TestConsentedDataView:
    def _grant_and_provider(self, farm_a, farm_a_headers, **overrides):
        res = _create(farm_a, farm_a_headers, **overrides)
        assert res.status_code == 200, res.text[:300]
        return res.json()["id"]

    def test_request_summary_projection_is_minimal(self, farm_a, farm_a_headers):
        """Review-01 Task 3: request_summary carries the minimum service
        scope — the human-readable field name is NOT part of it."""
        grant_id = self._grant_and_provider(farm_a, farm_a_headers)
        provider = _provider_client(farm_a)
        res = provider.get(f"/api/v1/governance/consent/{grant_id}/data")
        assert res.status_code == 200, res.text[:300]
        body = res.json()
        assert [i["field_ref"] for i in body["items"]] == ["F1"]
        item = body["items"][0]
        assert set(item) == {"field_ref", "crop", "declared_area_ac"}
        assert "name" not in item
        assert "geometry" not in item

    def test_field_summary_adds_the_field_name(self, farm_a, farm_a_headers):
        """field_summary additionally exposes the human-readable name."""
        grant_id = self._grant_and_provider(farm_a, farm_a_headers, categories=["field_summary"])
        provider = _provider_client(farm_a)
        body = provider.get(f"/api/v1/governance/consent/{grant_id}/data").json()
        item = body["items"][0]
        assert set(item) == {"field_ref", "name", "crop", "declared_area_ac"}
        assert item["name"] == "North Demo Field"

    def test_ungranted_field_never_appears(self, farm_a, farm_a_headers):
        """T03: a grant for F1 does not expose F2 through the same view."""
        grant_id = self._grant_and_provider(farm_a, farm_a_headers)
        provider = _provider_client(farm_a)
        body = provider.get(f"/api/v1/governance/consent/{grant_id}/data").json()
        refs = [i["field_ref"] for i in body["items"]]
        assert refs == ["F1"]

    def test_other_provider_is_denied_non_disclosing(self, farm_a, farm_a_headers):
        """T03 + review-01 Task 3: IND_B is not the recipient — the response
        is a generic 404 that does not reveal the grant exists."""
        grant_id = self._grant_and_provider(farm_a, farm_a_headers)
        other = make_client(farm_a.app.state.settings.database_url)
        login(other, "U_IND_B_ADMIN")
        res = other.get(f"/api/v1/governance/consent/{grant_id}/data")
        assert res.status_code == 404
        assert res.json()["error"]["code"] == "not_found"
        assert "items" not in res.json()
        # Same answer as for a grant that really does not exist:
        assert other.get("/api/v1/governance/consent/none/data").status_code == 404

    def test_owner_view_requires_consent_read(self, farm_a, farm_a_headers):
        """Review-01 Task 3: reading what your org shares needs consent.read;
        the farm operator gets the non-disclosing 404."""
        grant_id = self._grant_and_provider(farm_a, farm_a_headers)
        operator = make_client(farm_a.app.state.settings.database_url)
        login(operator, "U_FARM_A_OPERATOR")
        res = operator.get(f"/api/v1/governance/consent/{grant_id}/data")
        assert res.status_code == 404
        assert "items" not in res.json()

    def test_purpose_must_be_service_for_recipient_view(self, farm_a, farm_a_headers):
        """T03: regional-aggregation and training grants authorize no service
        view; the provider is not a party to them at all."""
        grant_id = self._grant_and_provider(
            farm_a, farm_a_headers, purpose="REGIONAL_AGG", recipient_org_ref=None, expires_at=None
        )
        provider = _provider_client(farm_a)
        res = provider.get(f"/api/v1/governance/consent/{grant_id}/data")
        assert res.status_code == 404

        grant_id = self._grant_and_provider(
            farm_a, farm_a_headers, purpose="TRAINING", recipient_org_ref=None, expires_at=None
        )
        res = provider.get(f"/api/v1/governance/consent/{grant_id}/data")
        assert res.status_code == 404

    def test_owner_always_sees_own_grant(self, farm_a, farm_a_headers):
        grant_id = self._grant_and_provider(farm_a, farm_a_headers)
        res = farm_a.get(f"/api/v1/governance/consent/{grant_id}/data")
        assert res.status_code == 200
        assert res.json()["items"][0]["field_ref"] == "F1"

    def test_unknown_grant_is_generic_404(self, farm_a):
        provider = _provider_client(farm_a)
        res = provider.get("/api/v1/governance/consent/none/data")
        assert res.status_code == 404

    def test_denial_audit_parity_unknown_vs_unauthorized(self, farm_a, farm_a_headers):
        """Review-02 Task 2: a caller with audit.read cannot distinguish an
        unknown grant from an existing grant they are not party to — the
        responses are identical AND their own audit log stays unchanged in
        both cases. The probe event lands in the OWNER's audit (useful,
        redacted security signal), never in the caller's."""
        grant_id = self._grant_and_provider(farm_a, farm_a_headers)
        other = make_client(farm_a.app.state.settings.database_url)
        login(other, "U_IND_B_ADMIN")  # INDUSTRIAL_ADMIN carries audit.read

        def audit_events():
            return other.get("/api/v1/governance/audit").json()["items"]

        before = audit_events()
        unknown = other.get("/api/v1/governance/consent/none/data")
        after_unknown = audit_events()
        denied = other.get(f"/api/v1/governance/consent/{grant_id}/data")
        after_denied = audit_events()

        # Identical, non-disclosing responses in both cases (correlation
        # ids are per-request by design and excluded from the comparison):
        assert unknown.status_code == denied.status_code == 404
        assert unknown.json()["error"]["code"] == denied.json()["error"]["code"]
        assert unknown.json()["error"]["message"] == denied.json()["error"]["message"]
        # The caller's own audit trail is unchanged by either attempt:
        assert before == after_unknown == after_denied

        # The owner, however, sees the probe — attributed, redacted:
        owner_events = farm_a.get("/api/v1/governance/audit").json()["items"]
        probe = [e for e in owner_events if e["action"] == "consent.access.denied"]
        assert len(probe) == 1
        assert probe[0]["actor_user_ref"] == "U_IND_B_ADMIN"
        assert probe[0]["details"].get("caller_org") == "IND_B"
        # No farm data or scope details in the probe event:
        assert "field_refs" not in probe[0]["details"]


class TestReceivedListingRedaction:
    """Review-02 Task 2: inactive grants in the received listing keep only
    minimal historical metadata — no protected field refs or scope details."""

    def _received(self, provider):
        return provider.get("/api/v1/governance/consent/received").json()["items"]

    def test_revoked_grant_scope_is_withheld(self, farm_a, farm_a_headers):
        grant_id = self._create_and_get_id(farm_a, farm_a_headers)
        provider = _provider_client(farm_a)
        items = self._received(provider)
        active = next(i for i in items if i["id"] == grant_id)
        assert active["status"] == "ACTIVE"
        assert active["data_scope"]["field_refs"] == ["F1"]

        res = farm_a.post(
            f"/api/v1/governance/consent/{grant_id}/revoke",
            json={"expected_version": 1},
            headers=farm_a_headers,
        )
        assert res.status_code == 200

        items = self._received(provider)
        revoked = next(i for i in items if i["id"] == grant_id)
        assert revoked["status"] == "REVOKED"
        assert "data_scope" not in revoked
        # Minimal historical metadata is retained:
        assert revoked["purpose"] == "SERVICE"
        assert revoked["owner_org"]["ref"] == "FARM_A"
        assert revoked["revoked_at"] is not None

    def test_expired_grant_scope_is_withheld(self, farm_a, farm_a_headers, operator_client):
        grant_id = self._create_and_get_id(
            farm_a, farm_a_headers, expires_at="2027-06-01T00:00:00+00:00"
        )
        provider = _provider_client(farm_a)
        assert next(i for i in self._received(provider) if i["id"] == grant_id)["data_scope"][
            "field_refs"
        ] == ["F1"]

        op = {"X-CSRF-Token": operator_client.cookies.get("prairieops_csrf")}
        operator_client.post(
            "/api/v1/demo/clock", json={"now": "2027-07-01T00:00:00+00:00"}, headers=op
        )
        try:
            provider = _provider_client(farm_a)  # fresh session under new time
            expired = next(i for i in self._received(provider) if i["id"] == grant_id)
            assert expired["status"] == "EXPIRED"
            assert "data_scope" not in expired
            assert expired["purpose"] == "SERVICE"
        finally:
            login(operator_client, "U_PLATFORM")
            operator_client.delete(
                "/api/v1/demo/clock",
                headers={"X-CSRF-Token": operator_client.cookies.get("prairieops_csrf")},
            )

    @staticmethod
    def _create_and_get_id(farm_a, farm_a_headers, **overrides):
        res = _create(farm_a, farm_a_headers, **overrides)
        assert res.status_code == 200, res.text[:300]
        return res.json()["id"]


class TestExpiryAndRevoke:
    def test_expired_grant_denies_immediately(self, farm_a, farm_a_headers, operator_client):
        """T04: advancing the injected clock past expiry blocks access at once."""
        res = _create(farm_a, farm_a_headers, expires_at="2027-06-01T00:00:00+00:00")
        grant_id = res.json()["id"]
        provider = _provider_client(farm_a)
        assert provider.get(f"/api/v1/governance/consent/{grant_id}/data").status_code == 200

        # Clock injection is a demo-operator operation (review-01 Task 2).
        op = {"X-CSRF-Token": operator_client.cookies.get("prairieops_csrf")}
        operator_client.post(
            "/api/v1/demo/clock", json={"now": "2027-07-01T00:00:00+00:00"}, headers=op
        )
        try:
            # The time jump also expires existing sessions (honest clock
            # semantics); the provider signs in again under the new time.
            provider = _provider_client(farm_a)
            denied = provider.get(f"/api/v1/governance/consent/{grant_id}/data")
            assert denied.status_code == 403
            assert denied.json()["error"]["code"] == "consent_expired"
        finally:
            # The operator re-signs-in under the injected time, then clears.
            login(operator_client, "U_PLATFORM")
            operator_client.delete(
                "/api/v1/demo/clock",
                headers={"X-CSRF-Token": operator_client.cookies.get("prairieops_csrf")},
            )

        # After clearing the clock the grant is valid again (time moved back):
        assert provider.get(f"/api/v1/governance/consent/{grant_id}/data").status_code == 200

    def test_revoke_blocks_and_is_idempotent(self, farm_a, farm_a_headers):
        """T04: revocation blocks new access immediately; retries change nothing."""
        res = _create(farm_a, farm_a_headers)
        grant = res.json()
        provider = _provider_client(farm_a)
        assert provider.get(f"/api/v1/governance/consent/{grant['id']}/data").status_code == 200

        res = farm_a.post(
            f"/api/v1/governance/consent/{grant['id']}/revoke",
            json={"expected_version": grant["state_version"]},
            headers={**farm_a_headers, "Idempotency-Key": "revoke-once"},
        )
        assert res.status_code == 200
        assert res.json()["status"] == "REVOKED"
        assert res.json()["state_version"] == 2

        denied = provider.get(f"/api/v1/governance/consent/{grant['id']}/data")
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "consent_revoked"

        # Retry with the same key: same state, no duplicate mutation.
        retry = farm_a.post(
            f"/api/v1/governance/consent/{grant['id']}/revoke",
            json={"expected_version": 1},
            headers={**farm_a_headers, "Idempotency-Key": "revoke-once"},
        )
        assert retry.status_code == 200
        assert retry.json()["state_version"] == 2

    def test_stale_version_conflict_changes_nothing(self, farm_a, farm_a_headers):
        """T05: revoking with a stale version is a 409; state is unchanged."""
        res = _create(farm_a, farm_a_headers)
        grant = res.json()

        # First revoke succeeds (version 1 -> 2).
        ok = farm_a.post(
            f"/api/v1/governance/consent/{grant['id']}/revoke",
            json={"expected_version": 1},
            headers=farm_a_headers,
        )
        assert ok.status_code == 200

        # Stale attempt with the old version: conflict, still revoked once.
        stale = farm_a.post(
            f"/api/v1/governance/consent/{grant['id']}/revoke",
            json={"expected_version": 1},
            headers=farm_a_headers,
        )
        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == "stale_version"
        assert stale.json()["error"]["details"]["current_version"] == 2

    def test_revoking_someone_elses_grant_is_404(self, farm_a, farm_a_headers):
        res = _create(farm_a, farm_a_headers)
        grant_id = res.json()["id"]
        farm_b = make_client(farm_a.app.state.settings.database_url)
        headers_b = login(farm_b, "U_FARM_B_OWNER")
        res = farm_b.post(
            f"/api/v1/governance/consent/{grant_id}/revoke",
            json={"expected_version": 1},
            headers=headers_b,
        )
        assert res.status_code == 404
        # The grant is untouched:
        grants = farm_a.get("/api/v1/governance/consent").json()["items"]
        target = next(g for g in grants if g["id"] == grant_id)
        assert target["status"] == "ACTIVE"


class TestGrantListing:
    def test_listing_is_own_org_only(self, farm_a, farm_a_headers):
        _create(farm_a, farm_a_headers)
        farm_b = make_client(farm_a.app.state.settings.database_url)
        login(farm_b, "U_FARM_B_OWNER")
        items = farm_b.get("/api/v1/governance/consent").json()["items"]
        assert items == []

    def test_recipient_listing_shows_received_grants(self, farm_a, farm_a_headers):
        """The provider panel: grants addressed to the active org only."""
        _create(farm_a, farm_a_headers)
        provider = _provider_client(farm_a, "U_IND_A_DISPATCH")
        res = provider.get("/api/v1/governance/consent/received")
        assert res.status_code == 200
        items = res.json()["items"]
        assert len(items) == 1
        assert items[0]["owner_org"]["ref"] == "FARM_A"
        assert items[0]["purpose"] == "SERVICE"
        assert items[0]["status"] == "ACTIVE"
        # The received list never carries the data itself:
        assert "items" not in items[0]

        # Another provider sees nothing addressed to it:
        other = make_client(farm_a.app.state.settings.database_url)
        login(other, "U_IND_B_ADMIN")
        assert other.get("/api/v1/governance/consent/received").json()["items"] == []

        # Farm users without consented.read cannot use the recipient panel:
        res = farm_a.get("/api/v1/governance/consent/received")
        assert res.status_code == 403
