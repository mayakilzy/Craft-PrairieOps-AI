"""Integration tests for /health and /ready (P00-T01, P00-T02).

/health is process-only. /ready must report not-ready — never a false
green — when the database is stopped, missing or not migrated.
"""

from conftest import make_client


def test_health_ok_without_database(tmp_path):
    """Health reflects the process only; it answers even with no usable DB."""
    client = make_client(f"sqlite:///{tmp_path / 'nonexistent.db'}")
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["demo_mode"] is True
    assert body["version"]
    assert "uptime_seconds" in body


def test_ready_not_ready_when_database_stopped(tmp_path):
    """P00-T02: stopped/missing database yields a truthful 503, not green."""
    client = make_client(f"sqlite:///{tmp_path / 'missing' / 'no.db'}")
    res = client.get("/api/v1/ready")
    assert res.status_code == 503
    error = res.json()["error"]
    assert error["code"] == "not_ready"
    assert error["details"]["reason"] == "database_unreachable"
    assert error["correlation_id"]


def test_ready_not_ready_when_migrations_missing(tmp_path):
    """Database file exists but schema was never applied -> not ready."""
    db = tmp_path / "empty.db"
    db.write_bytes(b"")  # an existing but schema-less SQLite file
    client = make_client(f"sqlite:///{db}")
    res = client.get("/api/v1/ready")
    assert res.status_code == 503
    error = res.json()["error"]
    assert error["code"] == "not_ready"
    assert error["details"]["reason"] in (
        "database_not_initialized",
        "migrations_not_current",
    )


def test_ready_ok_when_migrated(seeded_client):
    res = seeded_client.get("/api/v1/ready")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ready"
    assert body["database"]["migrations"] == "current"
    # p03_0007 (P03 review-01): work-window confirmation traceability.
    assert body["database"]["revision"] == "p03_0007"
    assert body["seed"]["seeded"] is True
    assert body["seed"]["counts"]["fields"] == 3
    assert body["seed"]["counts"]["signals"] == 4


def test_ready_error_envelope_shape(migrated_db, tmp_path):
    client = make_client(f"sqlite:///{tmp_path / 'ghost.db'}")
    res = client.get("/api/v1/ready")
    body = res.json()
    assert set(body) == {"error"}
    assert set(body["error"]) >= {"code", "message", "correlation_id"}


def test_request_id_header_echoed(seeded_client):
    res = seeded_client.get("/api/v1/health", headers={"X-Request-ID": "test-cid-42"})
    assert res.headers.get("X-Request-ID") == "test-cid-42"
