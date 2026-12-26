"""
ProtocolShield Audit Trail & Data Persistence Unit Tests
Verifies DuckDB audit log persistence, SHA-256 hashing, RBAC restrictions,
and patient express interest workflows.
"""
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def get_token_for(email: str, password: str) -> str:
    resp = client.post("/api/v1/auth/signin", json={"email": email, "password": password})
    assert resp.status_code == 200, f"Login failed for {email}: {resp.text}"
    return resp.json()["token"]


def test_audit_logs_rbac_enforcement():
    # 1. Unauthenticated request rejected
    unauth_resp = client.get("/api/v1/audit/logs")
    assert unauth_resp.status_code == 401

    # 2. Patient role rejected with 403 Forbidden
    patient_token = get_token_for("john.miller@patient.org", "Patient2026!")
    patient_resp = client.get(
        "/api/v1/audit/logs",
        headers={"Authorization": f"Bearer {patient_token}"}
    )
    assert patient_resp.status_code == 403

    # 3. Doctor role allowed with 200 OK
    doctor_token = get_token_for("elena.vance@novartis.com", "Novartis2026!")
    doctor_resp = client.get(
        "/api/v1/audit/logs",
        headers={"Authorization": f"Bearer {doctor_token}"}
    )
    assert doctor_resp.status_code == 200
    data = doctor_resp.json()
    assert isinstance(data, list)
    assert len(data) >= 5
    for item in data:
        assert "verification_hash" in item
        assert item["verification_hash"].startswith("SHA256:")


def test_create_audit_log_entry():
    doctor_token = get_token_for("elena.vance@novartis.com", "Novartis2026!")
    headers = {"Authorization": f"Bearer {doctor_token}"}

    payload = {
        "event_type": "PROTOCOL_AMENDMENT_PROPOSAL",
        "details": "Proposed Amendment AMD-01: Relax eGFR cutoff to 50 mL/min.",
        "resource_type": "PROTOCOL",
        "resource_id": "PS-ONC-2026-001"
    }

    create_resp = client.post("/api/v1/audit/logs", json=payload, headers=headers)
    assert create_resp.status_code == 200
    entry = create_resp.json()
    assert entry["event_type"] == payload["event_type"]
    assert entry["details"] == payload["details"]
    assert "Dr. Elena Vance" in entry["operator"]
    assert entry["verification_hash"].startswith("SHA256:")

    # Verify log appears in GET /audit/logs
    list_resp = client.get("/api/v1/audit/logs", headers=headers)
    assert list_resp.status_code == 200
    ids = [log["id"] for log in list_resp.json()]
    assert entry["id"] in ids


def test_patient_express_interest_lifecycle():
    patient_token = get_token_for("john.miller@patient.org", "Patient2026!")
    headers = {"Authorization": f"Bearer {patient_token}"}

    # 1. Express interest in trial
    payload = {
        "protocol_id": "PS-ONC-2026-001",
        "notes": "Patient expressed strong interest in participating."
    }
    interest_resp = client.post("/api/v1/patient/interest", json=payload, headers=headers)
    assert interest_resp.status_code == 200
    data = interest_resp.json()
    assert data["success"] is True
    assert data["protocol_id"] == "PS-ONC-2026-001"
    assert data["status"] == "SUBMITTED"

    # 2. Duplicate submission returns idempotent success
    dup_resp = client.post("/api/v1/patient/interest", json=payload, headers=headers)
    assert dup_resp.status_code == 200
    assert dup_resp.json()["success"] is True
    assert "already registered" in dup_resp.json()["message"]

    # 3. Patient can retrieve their interests
    my_interests = client.get("/api/v1/patient/interests", headers=headers)
    assert my_interests.status_code == 200
    items = my_interests.json()
    assert len(items) >= 1
    assert any(i["protocol_id"] == "PS-ONC-2026-001" for i in items)

    # 4. Doctor can view all patient interests
    doctor_token = get_token_for("elena.vance@novartis.com", "Novartis2026!")
    doc_interests = client.get("/api/v1/patient/interests", headers={"Authorization": f"Bearer {doctor_token}"})
    assert doc_interests.status_code == 200
    doc_items = doc_interests.json()
    assert any(i["protocol_id"] == "PS-ONC-2026-001" for i in doc_items)


# ── Cryptographic Audit Chain & DuckDB Reliability Tests ─────────────────────

def test_audit_chain_verification_endpoint():
    """
    Verifies that GET /api/v1/audit/verify traverses the SHA-256 hash chain,
    validates genesis linkage, and confirms 100% cryptographic integrity.
    """
    doctor_token = get_token_for("elena.vance@novartis.com", "Novartis2026!")
    patient_token = get_token_for("john.miller@patient.org", "Patient2026!")

    # 1. Patients are forbidden from verification endpoint
    patient_resp = client.get(
        "/api/v1/audit/verify",
        headers={"Authorization": f"Bearer {patient_token}"}
    )
    assert patient_resp.status_code == 403

    # 2. Doctors/investigators receive verified cryptographic report
    resp = client.get(
        "/api/v1/audit/verify",
        headers={"Authorization": f"Bearer {doctor_token}"}
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["valid"] is True, data.get("details")
    assert data["total_records_verified"] >= 5
    assert data["latest_head_hash"] is not None
    assert "Successfully verified" in data["details"]


def test_audit_chain_tamper_detection():
    """
    Simulates unauthorized direct database modification of an audit record
    and verifies that GET /api/v1/audit/verify detects the break in the chain.
    """
    from app.db.duckdb_client import db_client
    doctor_token = get_token_for("elena.vance@novartis.com", "Novartis2026!")

    # Read original record
    conn = db_client.get_connection()
    try:
        orig = conn.execute("SELECT id, details FROM audit_logs ORDER BY timestamp ASC LIMIT 1").fetchone()
        assert orig is not None
        target_id, orig_details = orig

        # Tamper with the details directly in the database
        conn.execute("UPDATE audit_logs SET details = 'UNAUTHORIZED TAMPERING DETECTED' WHERE id = ?", (target_id,))
    finally:
        conn.close()

    try:
        # Verification endpoint must catch the tampering
        verify_resp = client.get(
            "/api/v1/audit/verify",
            headers={"Authorization": f"Bearer {doctor_token}"}
        )
        assert verify_resp.status_code == 200
        data = verify_resp.json()
        assert data["valid"] is False
        assert data["tampered_event_id"] == target_id
        assert "tampered" in data["details"].lower() or "mismatch" in data["details"].lower()
    finally:
        # Restore the original details to keep audit log intact
        restore_conn = db_client.get_connection()
        try:
            restore_conn.execute("UPDATE audit_logs SET details = ? WHERE id = ?", (orig_details, target_id))
        finally:
            restore_conn.close()


def test_duckdb_atomic_transaction_rollback():
    """
    Verifies that DuckDBClient.transaction() executes atomically and rolls back
    all uncommitted changes when an exception is raised within the block.
    """
    from app.db.duckdb_client import db_client
    import uuid
    import pytest

    test_email = f"rollback.test.{uuid.uuid4().hex[:6]}@trial.org"
    with pytest.raises(ValueError, match="Simulated crash during transaction"):
        with db_client.transaction() as conn:
            conn.execute(
                """
                INSERT INTO users (id, name, email, password_hash, role)
                VALUES (?, 'Dr. Rollback', ?, 'hashed_pw', 'doctor')
                """,
                (f"usr-{uuid.uuid4().hex[:6]}", test_email)
            )
            # Trigger exception to force rollback
            raise ValueError("Simulated crash during transaction")

    # Confirm record was rolled back and does not exist in the database
    check_conn = db_client.get_connection()
    try:
        row = check_conn.execute("SELECT id FROM users WHERE email = ?", (test_email,)).fetchone()
        assert row is None, "Transaction rollback failed: uncommitted row was persisted!"
    finally:
        check_conn.close()


def test_duckdb_production_startup_fail_closed_on_lock(monkeypatch):
    """
    Verifies that in production mode, DuckDBClient does NOT silently fall back
    to :memory: when a database file is locked, but raises a RuntimeError.
    """
    import duckdb
    from app.core.config import settings
    from app.db.duckdb_client import DuckDBClient
    import pytest

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")

    def mock_locked_connect(path):
        raise duckdb.IOException("File is locked by another process")

    monkeypatch.setattr(duckdb, "connect", mock_locked_connect)

    with pytest.raises(RuntimeError, match=r"\[STARTUP FAILURE\] Production DuckDB database"):
        DuckDBClient(db_path="/tmp/mock_prod.duckdb")


def _create_isolated_audit_conn():
    import duckdb
    conn = duckdb.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE audit_logs (
            id VARCHAR PRIMARY KEY,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            user_id VARCHAR,
            user_name VARCHAR,
            user_role VARCHAR,
            action VARCHAR NOT NULL,
            resource_type VARCHAR NOT NULL,
            resource_id VARCHAR,
            details VARCHAR,
            previous_hash VARCHAR NOT NULL,
            verification_hash VARCHAR NOT NULL,
            chain_seq BIGINT,
            ip_address VARCHAR,
            reason_for_change VARCHAR,
            before_json VARCHAR,
            after_json VARCHAR
        )
        """
    )
    return conn


def test_seed_audit_logs_never_deletes_real_events_on_legacy_hash(monkeypatch):
    """
    S-4 regression: When aud-001 has a mismatched/legacy verification_hash AND real
    audit records (with 'aud-<hex>' IDs) exist, _seed_audit_logs_if_empty must NEVER
    delete the real records or overwrite aud-001.
    """
    from app.api.routes_audit import _seed_audit_logs_if_empty, _insert_audit_event_in_conn
    from app.core.config import settings

    monkeypatch.setattr(settings, "ENVIRONMENT", "test")
    monkeypatch.setattr(settings, "ENABLE_DEMO_SEEDING", True)

    conn = _create_isolated_audit_conn()
    try:
        _seed_audit_logs_if_empty(conn)
        real_event = _insert_audit_event_in_conn(
            conn=conn,
            user_id="usr-doc-1",
            user_name="Dr. Elena Vance",
            user_role="doctor",
            action="PROTOCOL_UPDATED",
            resource_type="PROTOCOL",
            resource_id="PS-ONC-2026-001",
            details="Real compliance event that must survive seed checks.",
        )
        assert real_event.id.startswith("aud-")

        conn.execute(
            "UPDATE audit_logs SET verification_hash = 'SHA256: legacy_mismatch' WHERE id = 'aud-001'"
        )

        # Running seed check must preserve real event and keep tampered aud-001 intact
        _seed_audit_logs_if_empty(conn)

        ids = {r[0] for r in conn.execute("SELECT id FROM audit_logs").fetchall()}
        assert real_event.id in ids, "Real audit record was deleted by seed check!"
        assert len(ids) == 6
        aud_001_hash = conn.execute(
            "SELECT verification_hash FROM audit_logs WHERE id = 'aud-001'"
        ).fetchone()[0]
        assert aud_001_hash == "SHA256: legacy_mismatch"
    finally:
        conn.close()


def test_seed_audit_logs_replaces_only_canonical_seed_ids_when_no_real_events(monkeypatch):
    """
    S-4 regression: When ONLY canonical seed rows exist with a legacy aud-001 hash,
    _seed_audit_logs_if_empty upgrades only aud-001..aud-005 cleanly, and
    allow_legacy_seed_reset=False leaves even seed-only mismatches untouched.
    """
    from app.api.routes_audit import _seed_audit_logs_if_empty, CANONICAL_SEED_IDS
    from app.core.config import settings

    monkeypatch.setattr(settings, "ENVIRONMENT", "test")
    monkeypatch.setattr(settings, "ENABLE_DEMO_SEEDING", True)

    conn = _create_isolated_audit_conn()
    try:
        _seed_audit_logs_if_empty(conn)
        conn.execute(
            "UPDATE audit_logs SET verification_hash = 'SHA256: legacy_seed_hash' WHERE id = 'aud-001'"
        )

        # Verification mode must NOT reset even when only canonical seed rows exist
        _seed_audit_logs_if_empty(conn, allow_legacy_seed_reset=False)
        still_mismatched = conn.execute(
            "SELECT verification_hash FROM audit_logs WHERE id = 'aud-001'"
        ).fetchone()[0]
        assert still_mismatched == "SHA256: legacy_seed_hash"

        # Default legacy upgrade mode replaces only exact canonical seed IDs
        _seed_audit_logs_if_empty(conn)
        rows = conn.execute("SELECT id, verification_hash FROM audit_logs ORDER BY chain_seq ASC").fetchall()
        assert tuple(r[0] for r in rows) == CANONICAL_SEED_IDS
        assert rows[0][1] != "SHA256: legacy_seed_hash"
        assert rows[0][1].startswith("SHA256: ")
    finally:
        conn.close()


def test_verify_endpoint_detects_tampered_aud001_verification_hash():
    """
    S-4 regression: GET /api/v1/audit/verify must report tampering when aud-001's
    verification_hash is altered, instead of silently re-seeding the ledger.
    """
    from app.db.duckdb_client import db_client

    doctor_token = get_token_for("elena.vance@novartis.com", "Novartis2026!")

    conn = db_client.get_connection()
    try:
        orig_row = conn.execute(
            "SELECT verification_hash FROM audit_logs WHERE id = 'aud-001'"
        ).fetchone()
        assert orig_row is not None
        orig_hash = orig_row[0]
        conn.execute(
            "UPDATE audit_logs SET verification_hash = 'SHA256: tampered_genesis_hash' WHERE id = 'aud-001'"
        )
    finally:
        conn.close()

    try:
        resp = client.get(
            "/api/v1/audit/verify",
            headers={"Authorization": f"Bearer {doctor_token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["valid"] is False
        assert data["tampered_event_id"] == "aud-001"
    finally:
        restore_conn = db_client.get_connection()
        try:
            restore_conn.execute(
                "UPDATE audit_logs SET verification_hash = ? WHERE id = 'aud-001'",
                (orig_hash,),
            )
        finally:
            restore_conn.close()

