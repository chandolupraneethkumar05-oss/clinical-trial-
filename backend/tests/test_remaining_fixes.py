"""
Regression tests covering remaining security, clinical correctness, and consistency fixes:
- S-1: Pre-LLM PHI de-identification scrubber (app.core.deid)
- C-10: Section-aware middle-of-document chunk selection for Gemini PDF extraction
- C-11: ALK rearrangement, KRAS G12C, prior checkpoint inhibitor, and NYHA class filters
- I-5: TELEHEALTH_PK mutation lowers invasiveness_weight and clears fasting_required consistently
- I-8: GET /audit/logs optional pagination & event_type filtering
- I-9: Doctor-submitted patient interest uses subject info rather than doctor's name/email
- S-4: Failed signin and staff PHI read access audit events
- S-7: CSP header + HSTS in production + HTML escaping in password-reset email bodies
"""
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.deid import redact_phi_with_report
from app.core.email_service import _build_email_bodies
from app.db.duckdb_client import db_client
from app.engine.cohort_simulator import cohort_engine
from app.engine.eligibility import evaluate_patient_against_criteria
from app.engine.optimizer_engine import protocol_optimizer
from app.engine.pdf_parser import ProtocolPDFParser
from app.main import app
from app.models.burden import AssessmentProcedure, InvasivenessTier, ProtocolVisit
from app.models.patient import CohortFilterCriteria
from app.models.protocol import ClinicalTrialProtocol, ProtocolEligibilityCriteria

client = TestClient(app)


def _signin(email: str, password: str) -> str:
    resp = client.post("/api/v1/auth/signin", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


def test_s1_phi_scrubber_redacts_identifiers_and_preserves_clinical_values():
    raw = (
        "Patient Name: Jane Doe, DOB: 04/12/1965, SSN 123-45-6789, MRN: AB123456, "
        "email jane.doe@example.com, phone (555) 123-4567, 123 Main Street, IP 192.168.1.10. "
        "Stage IV NSCLC, ECOG 1, eGFR 58 mL/min, PD-L1 TPS >= 50%, bilirubin <= 1.5 x ULN."
    )
    scrubbed, categories = redact_phi_with_report(raw)

    for secret in ("Jane Doe", "04/12/1965", "123-45-6789", "AB123456", "jane.doe@example.com", "(555) 123-4567", "123 Main Street", "192.168.1.10"):
        assert secret not in scrubbed, f"PHI token leaked: {secret}"
    for cat in ("SSN", "EMAIL", "PHONE", "MRN", "DOB", "PATIENT_NAME", "IP_ADDRESS", "STREET_ADDRESS"):
        assert cat in categories
    # Clinical thresholds must stay intact
    assert "Stage IV NSCLC" in scrubbed
    assert "ECOG 1" in scrubbed
    assert "eGFR 58 mL/min" in scrubbed
    assert "PD-L1 TPS >= 50%" in scrubbed


def test_c10_high_signal_excerpt_retains_middle_eligibility_and_soa():
    filler_block = ("Administrative appendix boilerplate text describing routine archival filing. " * 25) + "\n"
    middle_eligibility = (
        "\nSECTION 5: INCLUSION CRITERIA\n"
        "- Age >= 18 years, ECOG 0-1, eGFR >= 45 mL/min\n"
        "EXCLUSION CRITERIA\n"
        "- Active untreated brain metastases or active autoimmune disease\n"
        "SCHEDULE OF ASSESSMENTS\n"
        "- Week 0 Screening, Week 3 Cycle 2 CT scan, Week 12 biopsy\n"
    )
    full_text = ("PROTOCOL TITLE: Phase 3 Oncology Study Synopsis\n" + filler_block * 7 + middle_eligibility + filler_block * 7)
    assert len(full_text) > 25000

    excerpt = ProtocolPDFParser._select_high_signal_excerpt(full_text, budget=14000)
    assert len(excerpt) <= 14000
    assert "INCLUSION CRITERIA" in excerpt
    assert "SCHEDULE OF ASSESSMENTS" in excerpt
    assert "eGFR >= 45 mL/min" in excerpt


def test_c11_alk_kras_prior_io_nyha_individual_and_cohort_parity():
    criteria = CohortFilterCriteria(
        exclude_alk_rearrangement=True,
        require_kras_g12c=True,
        exclude_prior_checkpoint_inhibitor=True,
        max_nyha_class=1,
    )
    conn = db_client.get_connection()
    try:
        q, params = cohort_engine._build_filter_query(criteria, stage_level=4)
        count = conn.execute(q, params).fetchone()[0]
        assert isinstance(count, int) and count >= 0
        # Verify SQL clauses actually applied
        assert "alk_rearrangement = FALSE" in q
        assert "kras_g12c = TRUE" in q
        assert "prior_checkpoint_inhibitor = FALSE" in q
        assert "nyha_heart_failure_class <= ?" in q
    finally:
        conn.close()

    failing_patient = SimpleNamespace(
        alk_rearrangement=True,
        kras_g12c=False,
        prior_checkpoint_inhibitor=True,
        nyha_heart_failure_class=3,
    )
    evals, hard_fails, _ = evaluate_patient_against_criteria(failing_patient, criteria)
    params_checked = {e.clinical_parameter: e.status for e in evals}
    assert params_checked["alk_rearrangement"] == "FAIL"
    assert params_checked["kras_g12c"] == "FAIL"
    assert params_checked["prior_checkpoint_inhibitor"] == "FAIL"
    assert params_checked["nyha_heart_failure_class"] == "FAIL"
    assert len(hard_fails) == 3

    passing_patient = SimpleNamespace(
        alk_rearrangement=False,
        kras_g12c=True,
        prior_checkpoint_inhibitor=False,
        nyha_heart_failure_class=1,
    )
    evals_ok, hard_fails_ok, _ = evaluate_patient_against_criteria(passing_patient, criteria)
    assert all(e.status == "PASS" for e in evals_ok)
    assert hard_fails_ok == []


def test_i5_telehealth_pk_lowers_invasiveness_and_clears_fasting():
    from app.engine.burden_scorer import burden_engine

    visits = [
        ProtocolVisit(
            visit_id="V-01",
            week_number=3,
            visit_name="Cycle 2 PK Day",
            procedures=[
                AssessmentProcedure(
                    name="Dense Serial PK Blood Draw",
                    category=InvasivenessTier.MODERATELY_INVASIVE,
                    estimated_duration_minutes=360,
                    invasiveness_weight=6.0,
                    fasting_required=True,
                ),
                AssessmentProcedure(
                    name="Long Observation Suite",
                    category=InvasivenessTier.MODERATELY_INVASIVE,
                    estimated_duration_minutes=320,
                    invasiveness_weight=5.0,
                    fasting_required=True,
                ),
            ],
        )
    ]
    proto = ClinicalTrialProtocol(
        protocol_id="PS-TEST-PK-001",
        title="PK Parity Test",
        phase="Phase 2",
        indication="NSCLC",
        study_duration_weeks=24,
        visits=visits,
        eligibility=ProtocolEligibilityCriteria(
            inclusion_criteria=["Age >= 18"],
            exclusion_criteria=[],
            structured_filters={"min_age": 18},
        ),
        burden=burden_engine.calculate_protocol_burden(visits, 24),
    )

    proposals = protocol_optimizer.generate_amendments(proto)
    pk_prop = next(p for p in proposals if p.category == "TELEHEALTH_PK")
    updated = protocol_optimizer.apply_amendment_to_protocol(proto, pk_prop.amendment_id, approved_proposal=pk_prop)

    for proc in updated.visits[0].procedures:
        assert proc.estimated_duration_minutes == 60
        assert proc.invasiveness_weight <= 3.0
        assert proc.fasting_required is False
    # Serial PK keeps decentralized PK label; non-PK observation keeps its own label
    assert updated.visits[0].procedures[0].name == "Baseline Clinic Infusion + Decentralized In-Home Serial PK"
    assert "Long Observation Suite" in updated.visits[0].procedures[1].name


def test_i9_doctor_submitted_interest_does_not_overwrite_with_doctor_identity():
    doc_tok = _signin("elena.vance@novartis.com", "Novartis2026!")
    ext_subject = "EXT-SUBJECT-9988"
    resp = client.post(
        "/api/v1/patient/interest",
        json={"protocol_id": "PS-ONC-2026-001", "patient_id": ext_subject},
        headers={"Authorization": f"Bearer {doc_tok}"},
    )
    assert resp.status_code == 200, resp.text
    interest_id = resp.json()["interest_id"]

    conn = db_client.get_connection()
    try:
        row = conn.execute(
            "SELECT patient_name, patient_email FROM patient_interests WHERE id = ?",
            (interest_id,),
        ).fetchone()
        assert row is not None
        assert row[0] == f"Subject {ext_subject}"
        assert row[1] == ""
        conn.execute("DELETE FROM patient_interests WHERE id = ?", (interest_id,))
    finally:
        conn.close()


def test_s4_i8_auth_phi_audit_events_and_pagination():
    # Trigger a failed login event
    fail_resp = client.post(
        "/api/v1/auth/signin",
        json={"email": "unknown.audit.check@example.org", "password": "WrongPassword123!"},
    )
    assert fail_resp.status_code == 401

    doc_tok = _signin("elena.vance@novartis.com", "Novartis2026!")
    headers = {"Authorization": f"Bearer {doc_tok}"}

    # Trigger staff PHI read audit event
    scr_resp = client.get("/api/v1/patient/screenings", headers=headers)
    assert scr_resp.status_code == 200

    # Verify event_type filter & pagination on GET /audit/logs
    failed_logs = client.get("/api/v1/audit/logs?event_type=AUTH_SIGNIN_FAILED&limit=5", headers=headers)
    assert failed_logs.status_code == 200
    assert any("unknown.audit.check@example.org" in e["details"] for e in failed_logs.json())

    phi_logs = client.get("/api/v1/audit/logs?event_type=PHI_SCREENINGS_ACCESSED&limit=5", headers=headers)
    assert phi_logs.status_code == 200
    assert len(phi_logs.json()) >= 1

    paged = client.get("/api/v1/audit/logs?limit=2&offset=1", headers=headers)
    assert paged.status_code == 200
    assert len(paged.json()) == 2

    # Ensure audit chain remains completely valid after new events
    verify = client.get("/api/v1/audit/verify", headers=headers)
    assert verify.status_code == 200
    assert verify.json()["valid"] is True, verify.json().get("details")


def test_s7_security_headers_and_email_html_escaping(monkeypatch):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Content-Security-Policy" in resp.headers
    assert "default-src 'none'" in resp.headers["Content-Security-Policy"]

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    prod_resp = client.get("/")
    assert "Strict-Transport-Security" in prod_resp.headers

    _subj, _text, html_body = _build_email_bodies('<script>alert("x")</script>')
    assert "<script>" not in html_body
    assert "&lt;script&gt;" in html_body
