"""Review-01 Task 1: tenant-scoped consent idempotency.

Acceptance:
1. FARM_A and FARM_B can independently use the same idempotency key.
2. Neither receives information about the other's grant.
3. An identical authorized retry creates no duplicate grant or audit event.
4. A different payload with the same scoped key conflicts (409).
5. Concurrent retries preserve consistency (unique index + IntegrityError
   fallback); exactly one grant and one audit event survive.
"""

import threading

from conftest import login, make_client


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


def _create(client, headers, key, **overrides):
    return client.post(
        "/api/v1/governance/consent",
        json=_grant_body(**overrides),
        headers={**headers, "Idempotency-Key": key},
    )


def _client_as(seeded_client, ref):
    client = make_client(seeded_client.app.state.settings.database_url)
    headers = login(client, ref)
    return client, headers


def test_same_key_used_independently_by_two_tenants(seeded_client):
    """Both farms use the same key; each gets its own grant, no leakage."""
    farm_a, headers_a = _client_as(seeded_client, "U_FARM_A_OWNER")
    farm_b, headers_b = _client_as(seeded_client, "U_FARM_B_OWNER")

    res_a = _create(farm_a, headers_a, "shared-key-1")
    assert res_a.status_code == 200, res_a.text[:300]
    res_b = _create(farm_b, headers_b, "shared-key-1", field_refs=["FB1"])
    assert res_b.status_code == 200, res_b.text[:300]

    grant_a, grant_b = res_a.json(), res_b.json()
    assert grant_a["id"] != grant_b["id"]
    assert grant_a["owner_org"]["ref"] == "FARM_A"
    assert grant_b["owner_org"]["ref"] == "FARM_B"
    assert grant_b["data_scope"]["field_refs"] == ["FB1"]
    # Neither response mentions the other tenant:
    assert "FARM_B" not in res_a.text and "Prairie Demo Farm B" not in res_a.text
    assert "F1" not in res_b.text


def test_identical_retry_returns_same_grant_without_duplicates(seeded_client):
    farm_a, headers = _client_as(seeded_client, "U_FARM_A_OWNER")
    first = _create(farm_a, headers, "retry-key")
    again = _create(farm_a, headers, "retry-key")
    assert first.status_code == 200 and again.status_code == 200
    assert first.json()["id"] == again.json()["id"]

    # Exactly one SERVICE grant and one consent.created audit event.
    grants = farm_a.get("/api/v1/governance/consent").json()["items"]
    assert len([g for g in grants if g["id"] == first.json()["id"]]) == 1
    events = farm_a.get("/api/v1/governance/audit").json()["items"]
    created = [e for e in events if e["action"] == "consent.created"]
    assert len(created) == 1


def test_same_key_across_tenants_keeps_audit_events_separate(seeded_client):
    """Audit idempotency is scoped too: FARM_B's grant event is not
    suppressed by FARM_A's identical key."""
    farm_a, headers_a = _client_as(seeded_client, "U_FARM_A_OWNER")
    farm_b, headers_b = _client_as(seeded_client, "U_FARM_B_OWNER")
    _create(farm_a, headers_a, "audit-key")
    _create(farm_b, headers_b, "audit-key", field_refs=["FB1"])

    events_b = farm_b.get("/api/v1/governance/audit").json()["items"]
    assert len([e for e in events_b if e["action"] == "consent.created"]) == 1


def test_conflicting_payload_with_same_key_is_409(seeded_client):
    farm_a, headers = _client_as(seeded_client, "U_FARM_A_OWNER")
    first = _create(farm_a, headers, "conflict-key")
    assert first.status_code == 200

    # Same key, different field scope (or recipient/expires/purpose) -> 409.
    conflict = _create(farm_a, headers, "conflict-key", field_refs=["F1", "F2"])
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"

    conflict = _create(farm_a, headers, "conflict-key", recipient_org_ref="IND_B")
    assert conflict.status_code == 409

    # State unchanged: still exactly one grant for this tenant.
    grants = farm_a.get("/api/v1/governance/consent").json()["items"]
    assert len([g for g in grants if g["id"] == first.json()["id"]]) == 1


def test_concurrent_retries_preserve_consistency(seeded_client):
    """Two sessions of the SAME organization race the same key: the unique
    (owner_org_id, idempotency_key) index plus the IntegrityError fallback
    leave exactly one grant and one audit event, and BOTH workers complete
    successfully with the same grant id (review-02 Task 3)."""
    farm_a, headers = _client_as(seeded_client, "U_FARM_A_OWNER")
    farm_a2, headers2 = _client_as(seeded_client, "U_FARM_A_MANAGER")

    barrier = threading.Barrier(2)
    results: dict[str, object] = {}

    def shoot(name, client, hdrs):
        barrier.wait(timeout=10)
        results[name] = _create(client, hdrs, "race-key")

    threads = [
        threading.Thread(target=shoot, args=("owner", farm_a, headers)),
        threading.Thread(target=shoot, args=("manager", farm_a2, headers2)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    # Both workers must have completed and recorded a response BEFORE any
    # comparison (owner maintenance item: a silently-crashed thread that
    # never wrote its result would otherwise look like success), and both
    # must have succeeded with the same grant id.
    assert set(results) == {"owner", "manager"}, results
    for name, res in results.items():
        assert res.status_code == 200, (name, res.text[:300])  # type: ignore[attr-defined]
    grant_ids = {results[name].json()["id"] for name in results}
    assert len(grant_ids) == 1, results
    grants = farm_a.get("/api/v1/governance/consent").json()["items"]
    assert len([g for g in grants if g["id"] in grant_ids]) == 1
    events = farm_a.get("/api/v1/governance/audit").json()["items"]
    assert len([e for e in events if e["action"] == "consent.created"]) == 1


def test_identical_retry_after_expiry_returns_original(seeded_client, operator_client):
    """Review-02 Task 3: a genuine identical retry still returns the original
    grant after it expired — the idempotency lookup precedes validation, so
    the now-historical expiry check does not reject the retry."""
    farm_a, headers = _client_as(seeded_client, "U_FARM_A_OWNER")
    first = _create(farm_a, headers, "late-retry", expires_at="2027-06-01T00:00:00+00:00")
    assert first.status_code == 200

    op = {"X-CSRF-Token": operator_client.cookies.get("prairieops_csrf")}
    operator_client.post(
        "/api/v1/demo/clock", json={"now": "2027-07-01T00:00:00+00:00"}, headers=op
    )
    try:
        # Same caller re-signs-in under the advanced clock and retries.
        farm_a, headers = _client_as(seeded_client, "U_FARM_A_OWNER")
        retry = _create(farm_a, headers, "late-retry", expires_at="2027-06-01T00:00:00+00:00")
        assert retry.status_code == 200, retry.text[:300]
        assert retry.json()["id"] == first.json()["id"]
        assert retry.json()["status"] == "EXPIRED"  # honest state, no duplicate
        grants = farm_a.get("/api/v1/governance/consent").json()["items"]
        assert len([g for g in grants if g["id"] == first.json()["id"]]) == 1
        events = farm_a.get("/api/v1/governance/audit").json()["items"]
        assert len([e for e in events if e["action"] == "consent.created"]) == 1
    finally:
        login(operator_client, "U_PLATFORM")
        operator_client.delete(
            "/api/v1/demo/clock",
            headers={"X-CSRF-Token": operator_client.cookies.get("prairieops_csrf")},
        )


def test_equivalent_timezone_offset_is_idempotent(seeded_client):
    """Review-02 Task 3: expiry timestamps are normalized to UTC before
    persistence and fingerprinting — the same instant in a different
    offset is an identical retry, not a conflict."""
    farm_a, headers = _client_as(seeded_client, "U_FARM_A_OWNER")
    first = _create(farm_a, headers, "tz-key", expires_at="2027-06-01T00:00:00+00:00")
    assert first.status_code == 200
    # Same instant expressed as +02:00:
    retry = _create(farm_a, headers, "tz-key", expires_at="2027-06-01T02:00:00+02:00")
    assert retry.status_code == 200, retry.text[:300]
    assert retry.json()["id"] == first.json()["id"]
    # Stored expiry is normalized to UTC regardless of the request offset:
    assert first.json()["expires_at"] == "2027-06-01T00:00:00+00:00"
