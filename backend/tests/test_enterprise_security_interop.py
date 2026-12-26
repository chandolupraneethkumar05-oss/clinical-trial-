"""
Tests for feature branch feat/enterprise-security-interop:
- S-2: Dual-mode HttpOnly SameSite=Lax cookie auth, CSRF Origin guard, logout cookie clearing
- S-5: Per-account failed-login lockout/backoff
- S-8: Google OIDC google_sub binding prevents silent cross-identity takeover
- S-3: Protocol owner_id scoping blocks cross-doctor overwrite / criteria verify / amendment apply
- S-4 / I-11: Part 11 audit metadata columns + signed JSON/CSV audit export
- Atomic batch optimizer endpoint (/api/v1/optimizer/apply-batch) with joint non-double-counted deltas
- P3-1: CDISC USDM JSON, HL7 FHIR R4 Bundle, and CDISC ODM XML exports
"""
import json
import uuid
import xml.etree.ElementTree as ET
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.security import AUTH_COOKIE_NAME, account_lockout, hash_password
from app.db.duckdb_client import db_client
from app.main import app

client = TestClient(app)


def _signin_client(email: str, password: str) -> tuple[TestClient, str]:
    c = TestClient(app)
    resp = c.post("/api/v1/auth/signin", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return c, resp.json()["token"]


def test_s2_httponly_cookie_auth_csrf_guard_and_logout():
    c, _tok = _signin_client("elena.vance@novartis.com", "Novartis2026!")

    set_cookie = c.cookies.get(AUTH_COOKIE_NAME)
    assert set_cookie, "HttpOnly auth cookie must be issued on signin"

    # Cookie-only GET /auth/me succeeds without Authorization header
    me_resp = c.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "elena.vance@novartis.com"

    # Cookie-authenticated unsafe request from untrusted Origin is blocked (CSRF)
    csrf_resp = c.post(
        "/api/v1/audit/logs",
        json={"event_type": "CSRF_BLOCK_CHECK", "details": "Should be denied"},
        headers={"Origin": "https://attacker.evil.example"},
    )
    assert csrf_resp.status_code == 403
    assert "csrf" in csrf_resp.json()["detail"].lower()

    # Logout clears cookie and blacklists token
    logout_resp = c.post("/api/v1/auth/logout")
    assert logout_resp.status_code == 200
    after_resp = c.get("/api/v1/auth/me")
    assert after_resp.status_code == 401


def test_s5_per_account_lockout_after_repeated_failures(monkeypatch):
    monkeypatch.setenv("LOCKOUT_IN_TESTS", "1")
    account_lockout.clear()
    target_email = f"lockout.{uuid.uuid4().hex[:6]}@example.org"
    try:
        for _ in range(10):
            r = client.post(
                "/api/v1/auth/signin",
                json={"email": target_email, "password": "WrongPassword99!"},
            )
            assert r.status_code == 401

        locked_resp = client.post(
            "/api/v1/auth/signin",
            json={"email": target_email, "password": "WrongPassword99!"},
        )
        assert locked_resp.status_code == 429
        assert "Retry-After" in locked_resp.headers
    finally:
        account_lockout.clear()


def test_s8_google_sub_binding_rejects_mismatched_identity(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "test-google-client-id.apps.googleusercontent.com")
    email = f"oidc.bind.{uuid.uuid4().hex[:6]}@example.org"
    uid = f"usr-{uuid.uuid4().hex[:8]}"

    conn = db_client.get_connection()
    try:
        conn.execute(
            "INSERT INTO users (id, name, email, password_hash, role, organization, provider, token_version, google_sub) VALUES (?, 'Bind User', ?, ?, 'patient', 'Test', 'google', 1, 'sub-original-123')",
            (uid, email, hash_password("StrongPass123!")),
        )
    finally:
        conn.close()

    try:
        with patch(
            "app.api.routes_auth.google_id_token.verify_oauth2_token",
            return_value={
                "iss": "https://accounts.google.com",
                "email_verified": True,
                "email": email,
                "sub": "sub-attacker-999",
                "name": "Spoofed User",
            },
        ):
            resp = client.post("/api/v1/auth/google", json={"id_token": "fake.jwt.token"})
        assert resp.status_code == 403
        assert "different google identity" in resp.json()["detail"].lower()
    finally:
        cleanup = db_client.get_connection()
        try:
            cleanup.execute("DELETE FROM users WHERE id = ?", (uid,))
        finally:
            cleanup.close()


def test_s3_protocol_ownership_blocks_cross_doctor_verify_and_amend():
    _c_owner, owner_tok = _signin_client("elena.vance@novartis.com", "Novartis2026!")
    other_uid = f"usr-{uuid.uuid4().hex[:8]}"
    other_email = f"other.doc.{uuid.uuid4().hex[:6]}@hospital.org"
    proto_id = f"PS-OWN-{uuid.uuid4().hex[:6].upper()}"

    # Load canonical template JSON to store as owned uploaded protocol
    tpl = client.get("/api/v1/protocol/sample").json()
    tpl["protocol_id"] = proto_id

    conn = db_client.get_connection()
    try:
        owner_id = conn.execute(
            "SELECT id FROM users WHERE lower(email) = 'elena.vance@novartis.com'"
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO users (id, name, email, password_hash, role, organization, provider, token_version) VALUES (?, 'Dr. Other', ?, ?, 'doctor', 'Other Hosp', 'email', 1)",
            (other_uid, other_email, hash_password("OtherDoc2026!")),
        )
        conn.execute(
            "INSERT INTO uploaded_protocols (protocol_id, data_json, uploaded_by, owner_id, uploaded_at) VALUES (?, ?, 'elena.vance@novartis.com', ?, CURRENT_TIMESTAMP)",
            (proto_id, json.dumps(tpl), owner_id),
        )
    finally:
        conn.close()

    try:
        _c_other, other_tok = _signin_client(other_email, "OtherDoc2026!")
        other_headers = {"Authorization": f"Bearer {other_tok}"}

        # Cross-doctor verify blocked
        ver_resp = client.post(
            f"/api/v1/protocol/{proto_id}/criteria/verify",
            headers=other_headers,
            json={"structured_filters": {"min_egfr": 45.0}, "notes": "Unauthorized edit"},
        )
        assert ver_resp.status_code == 403

        # Cross-doctor optimizer apply blocked
        props = client.post("/api/v1/optimizer/propose-amendments", headers=other_headers, json=tpl).json()
        assert len(props) >= 1
        amend_resp = client.post(
            "/api/v1/optimizer/apply-amendment",
            headers=other_headers,
            json={"protocol": tpl, "amendment_id": props[0]["amendment_id"], "approved_proposal": props[0]},
        )
        assert amend_resp.status_code == 403

        # Owner verify succeeds and records Part 11 reason_for_change / before_json / after_json
        owner_ver = client.post(
            f"/api/v1/protocol/{proto_id}/criteria/verify",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"structured_filters": {"min_egfr": 50.0, "max_ecog": 1}, "notes": "Owner approved threshold"},
        )
        assert owner_ver.status_code == 200
    finally:
        cleanup = db_client.get_connection()
        try:
            cleanup.execute("DELETE FROM uploaded_protocols WHERE protocol_id = ?", (proto_id,))
            cleanup.execute("DELETE FROM users WHERE id = ?", (other_uid,))
        finally:
            cleanup.close()


def test_s4_audit_export_json_and_csv_with_digest():
    _c_doc, doc_tok = _signin_client("elena.vance@novartis.com", "Novartis2026!")
    _c_pat, pat_tok = _signin_client("john.miller@patient.org", "Patient2026!")

    assert client.get("/api/v1/audit/export?format=json", headers={"Authorization": f"Bearer {pat_tok}"}).status_code == 403

    j_resp = client.get("/api/v1/audit/export?format=json", headers={"Authorization": f"Bearer {doc_tok}"})
    assert j_resp.status_code == 200
    data = j_resp.json()
    assert data["total_records"] >= 5
    assert len(data["export_sha256"]) == 64
    assert data["latest_head_hash"].startswith("SHA256:")
    assert "reason_for_change" in data["records"][0]
    assert "ip_address" in data["records"][0]

    csv_resp = client.get("/api/v1/audit/export?format=csv", headers={"Authorization": f"Bearer {doc_tok}"})
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    assert len(csv_resp.headers.get("x-export-sha256", "")) == 64
    assert "verification_hash" in csv_resp.text.splitlines()[0]


def test_optimizer_apply_batch_atomic_joint_delta():
    _c_doc, doc_tok = _signin_client("elena.vance@novartis.com", "Novartis2026!")
    headers = {"Authorization": f"Bearer {doc_tok}"}

    tpl = client.get("/api/v1/protocol/sample").json()
    props = client.post("/api/v1/optimizer/propose-amendments", headers=headers, json=tpl).json()
    assert len(props) >= 2
    chosen = props[:2]
    resp = client.post(
        "/api/v1/optimizer/apply-batch",
        headers=headers,
        json={
            "protocol": tpl,
            "amendment_ids": [p["amendment_id"] for p in chosen],
            "approved_proposals": {p["amendment_id"]: p for p in chosen},
            "human_approved": False,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["applied_ids"]) == 2
    delta = body["combined_delta"]
    assert delta["joint_candidate_lift"] == delta["updated_eligible_count"] - delta["baseline_eligible_count"]
    assert abs(delta["joint_pbi_reduction"] - (delta["baseline_pbi_score"] - delta["updated_pbi_score"])) < 0.2

    logs = client.get("/api/v1/audit/logs?event_type=PROTOCOL_AMENDMENTS_BATCH_APPLIED&limit=5", headers=headers).json()
    assert len(logs) >= 1


def test_p3_1_usdm_fhir_odm_exports():
    _c_doc, doc_tok = _signin_client("elena.vance@novartis.com", "Novartis2026!")
    headers = {"Authorization": f"Bearer {doc_tok}"}

    usdm = client.get("/api/v1/protocol/PS-ONC-2026-001/export/usdm", headers=headers)
    assert usdm.status_code == 200
    u_data = usdm.json()
    assert u_data["usdmVersion"] == "3.0.0"
    assert len(u_data["study"]["versions"][0]["studyDesigns"][0]["encounters"]) > 0

    fhir = client.get("/api/v1/protocol/PS-ONC-2026-001/export/fhir", headers=headers)
    assert fhir.status_code == 200
    f_data = fhir.json()
    assert f_data["resourceType"] == "Bundle"
    types = {e["resource"]["resourceType"] for e in f_data["entry"]}
    assert types == {"ResearchStudy", "Group"}

    odm = client.get("/api/v1/protocol/PS-ONC-2026-001/export/odm", headers=headers)
    assert odm.status_code == 200
    assert "application/xml" in odm.headers["content-type"]
    root = ET.fromstring(odm.text)
    assert root.tag.endswith("ODM")
    assert any(el.tag.endswith("StudyEventDef") for el in root.iter())
