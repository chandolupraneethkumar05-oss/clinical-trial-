"""
ProtocolShield Clinical Extraction Accuracy, Provenance & Screening Safety Regression Suite
Tests every safety guarantee introduced to eliminate invented defaults and ensure
transparent provenance, ambiguity flagging, and human verification before clinical screening.
"""
import json
import uuid
import pymupdf as fitz
from fastapi.testclient import TestClient

from app.main import app
from app.db.duckdb_client import db_client
from app.engine.pdf_parser import ProtocolPDFParser
from app.engine.cohort_simulator import CohortSimulationEngine
from app.models.patient import CohortFilterCriteria
from app.models.protocol import ClinicalTrialProtocol, ProtocolEligibilityCriteria, StructuredCriterion
from app.api.routes_patient import PatientScreeningInput, evaluate_patient_against_protocol
from app.api.routes_protocol import normalize_uploaded_protocol_record

client = TestClient(app)


def _signin(email: str, password: str) -> str:
    resp = client.post("/api/v1/auth/signin", json={"email": email, "password": password})
    assert resp.status_code == 200, f"Login failed for {email}: {resp.text}"
    return resp.json()["token"]


def _build_pdf_bytes(pages: list[list[str]], with_image: bool = False) -> bytes:
    doc = fitz.open()
    for page_lines in pages:
        page = doc.new_page()
        y = 50
        for ln in page_lines:
            page.insert_text((45, y), ln)
            y += 18
        if with_image and not page_lines:
            pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 80), False)
            pix.clear_with(220)
            page.insert_image(fitz.Rect(40, 40, 200, 200), pixmap=pix)
    raw = doc.tobytes()
    doc.close()
    return raw


# ── 1. Missing Criteria Never Become Invented Defaults ───────────────────────

def test_missing_clinical_criteria_remain_unknown_never_defaulted():
    pdf_bytes = _build_pdf_bytes([[
        "Exploratory Protocol ABC-101",
        "Brief observational protocol summary with no lab cutoffs or eligibility thresholds.",
        "Visits:",
        "Screening Visit - Week -1: Informed Consent",
        "Baseline Cycle 1 Day 1 - Week 0: Vital Signs",
        "End of Treatment - Week 12: Vital Signs",
    ]])
    parsed = ProtocolPDFParser().parse(pdf_bytes, "minimal_unrestricted.pdf")
    filters = parsed.eligibility.structured_filters

    assert "min_egfr" not in filters
    assert "max_ecog" not in filters
    assert "min_age" not in filters
    assert "max_age" not in filters
    assert "allowed_stages" not in filters
    assert "min_prior_lines" not in filters
    assert "max_prior_lines" not in filters
    assert "exclude_active_brain_mets" not in filters
    assert "allow_stable_brain_mets" not in filters
    assert "exclude_active_autoimmune" not in filters
    assert "target_biomarker_egfr_negative" not in filters

    assert parsed.eligibility.inclusion_criteria == []
    assert parsed.eligibility.exclusion_criteria == []
    assert parsed.target_enrollment is None
    assert parsed.eligibility.has_unverified_criteria is True

    for expected_missing in ("egfr_ml_min", "ecog_score", "age", "cancer_stage", "cns_status"):
        assert expected_missing in parsed.eligibility.missing_required_domains

    by_id = {c.criterion_id: c for c in parsed.eligibility.criteria}
    assert by_id["CRIT-EGFR"].review_status == "UNEXTRACTED"
    assert by_id["CRIT-EGFR"].threshold is None
    assert by_id["CRIT-ECOG"].review_status == "UNEXTRACTED"
    assert by_id["CRIT-ECOG"].threshold is None
    assert by_id["CRIT-AGE"].review_status == "UNEXTRACTED"
    assert by_id["CRIT-AGE"].threshold is None


def test_renal_egfr_mention_never_triggers_egfr_mutation_biomarker():
    pdf_bytes = _build_pdf_bytes([[
        "A Phase II Study in Metastatic NSCLC",
        "Inclusion Criteria:",
        "1. Adults aged 18 years or older with Stage IV NSCLC.",
        "2. Renal function: eGFR >= 50 mL/min/1.73m2 and ECOG <= 1.",
        "Exclusion Criteria:",
        "1. Active CNS metastases.",
    ]])
    parsed = ProtocolPDFParser().parse(pdf_bytes, "nsclc_renal_only.pdf")
    filters = parsed.eligibility.structured_filters

    assert filters["min_egfr"] == 50.0
    assert "target_biomarker_egfr_negative" not in filters


# ── 2. Ambiguous / Conflicting Criteria Detection & Screening Block ──────────

def test_conflicting_eligibility_thresholds_flagged_ambiguous_and_block_screening():
    pdf_bytes = _build_pdf_bytes([
        [
            "Phase III Oncology Protocol With Conflicting Cutoffs",
            "Inclusion Criteria:",
            "1. Age >= 18 years, ECOG 0 or 1.",
            "2. Adequate renal function defined as eGFR >= 60 mL/min/1.73m2.",
        ],
        [
            "Amendment Note — Renal Eligibility Criteria:",
            "Patients must demonstrate CrCl or eGFR >= 45 mL/min/1.73m2.",
            "Exclusion Criteria:",
            "Any known brain metastases excluded regardless of treatment status.",
            "Exclusion Exception Clause:",
            "Stable treated and radiographically stable brain metastases permitted.",
        ],
    ])
    parsed = ProtocolPDFParser().parse(pdf_bytes, "conflicting_rules.pdf")
    filters = parsed.eligibility.structured_filters

    # Conflicting eGFR and CNS rules must be popped rather than silently picking one
    assert "min_egfr" not in filters
    assert "allow_stable_brain_mets" not in filters
    assert parsed.eligibility.has_conflicting_criteria is True
    assert parsed.eligibility.has_unverified_criteria is True
    assert len(parsed.eligibility.extraction_warnings) >= 2

    by_id = {c.criterion_id: c for c in parsed.eligibility.criteria}
    assert by_id["CRIT-EGFR"].review_status == "AMBIGUOUS"
    assert by_id["CRIT-EGFR"].criterion_type == "CONFLICT"
    assert by_id["CRIT-EGFR"].conflict_details
    assert by_id["CRIT-CNS"].review_status == "AMBIGUOUS"
    assert by_id["CRIT-CNS"].criterion_type == "CONFLICT"

    # Patient screening must NOT return ELIGIBLE and score must be None
    patient = PatientScreeningInput(
        age=55,
        cancer_stage="Stage IV (Oligometastatic)",
        ecog_score=0,
        egfr_ml_min=95.0,
        has_active_brain_mets=False,
        has_stable_brain_mets=False,
    )
    match = evaluate_patient_against_protocol(patient, parsed)
    assert match.match_status == "REQUIRES_REVIEW"
    assert match.evaluation_state == "NEEDS_REVIEW"
    assert match.match_score_pct is None
    assert match.has_conflicting_protocol_criteria is True


# ── 3. Scanned / Image-Only, Corrupt, and Multi-Page Provenance ──────────────

def test_scanned_image_only_pdf_reports_ocr_required_with_zero_fabrications():
    scanned_bytes = _build_pdf_bytes([[]], with_image=True)
    parsed = ProtocolPDFParser().parse(scanned_bytes, "scanned_protocol.pdf")

    assert parsed.extraction_status == "ocr_required"
    assert parsed.extracted_page_count == 1
    assert parsed.visits == []
    assert parsed.eligibility.structured_filters == {}
    assert parsed.eligibility.inclusion_criteria == []
    assert parsed.eligibility.exclusion_criteria == []
    assert parsed.eligibility.has_unverified_criteria is True
    assert parsed.burden.composite_pbi_score == 0.0


def test_multipage_pdf_records_accurate_page_and_evidence_snippet():
    pdf_bytes = _build_pdf_bytes([
        [
            "PROTOCOLSHIELD MULTIPAGE TEST TRIAL",
            "Sponsor Overview & Administrative Header",
        ],
        [
            "Inclusion Criteria:",
            "1. Age >= 21 and <= 70 years with Stage IIIB NSCLC.",
            "2. Renal function: eGFR >= 55 mL/min and ECOG <= 1.",
            "Exclusion Criteria:",
            "1. Untreated active CNS metastases (stable treated lesions permitted).",
        ],
    ])
    parsed = ProtocolPDFParser().parse(pdf_bytes, "multipage_trial.pdf")
    by_id = {c.criterion_id: c for c in parsed.eligibility.criteria}

    assert parsed.extracted_page_count == 2
    assert by_id["CRIT-EGFR"].source_type == "PDF_EXTRACTED"
    assert by_id["CRIT-EGFR"].source_page == 2
    assert "55" in (by_id["CRIT-EGFR"].source_text or "")
    assert by_id["CRIT-ECOG"].source_page == 2
    assert by_id["CRIT-AGE"].source_page == 2


# ── 4. Cohort & Patient Screening Safety When Filters Are Minimal ────────────

def test_cohort_filter_criteria_has_no_hidden_defaults_and_runs_null_safely():
    empty_criteria = CohortFilterCriteria()
    for field_name in CohortFilterCriteria.model_fields:
        if field_name == "alt_uln_reference":
            continue
        assert getattr(empty_criteria, field_name) is None

    minimal_criteria = CohortFilterCriteria(min_egfr=50.0)
    sim = CohortSimulationEngine()
    funnel = sim.simulate_eligibility_funnel(minimal_criteria)
    assert funnel["total_population"] >= 0
    assert funnel["final_eligible_count"] <= funnel["total_population"]
    by_stage = {s["stage"]: s["count"] for s in funnel["funnel_stages"]}
    # Unspecified Age/Stage and ECOG must NOT drop candidates
    assert by_stage["Age & Cancer Stage"] == funnel["total_population"]
    assert by_stage["ECOG Performance (Unspecified)"] == funnel["total_population"]
    # Specified eGFR >= 50 filters organ/lab tier cleanly when cohort has mixed eGFR
    assert funnel["final_eligible_count"] == by_stage["Comorbidity & Final Eligibility"]


def test_mandatory_failure_overrides_high_score_and_ai_unverified_blocks_eligible():
    proto = ClinicalTrialProtocol(
        protocol_id="PS-EXT-AI-TEST-01",
        title="AI Extracted Protocol",
        phase="Phase II",
        indication="NSCLC",
        eligibility=ProtocolEligibilityCriteria(
            inclusion_criteria=["Age >= 18", "ECOG <= 1", "eGFR >= 50"],
            exclusion_criteria=["Active brain metastases excluded"],
            structured_filters={"min_age": 18, "max_ecog": 1, "min_egfr": 50.0, "allow_stable_brain_mets": True},
            criteria=[
                StructuredCriterion(
                    criterion_id="CRIT-EGFR",
                    description="eGFR >= 50 mL/min",
                    clinical_parameter="egfr_ml_min",
                    comparator=">=",
                    threshold=50.0,
                    source_type="AI_EXTRACTED",
                    extraction_method="gemini_ai",
                    validation_status="AI_EXTRACTED",
                    review_status="NEEDS_REVIEW",
                )
            ],
            has_unverified_criteria=True,
        ),
        extraction_status="gemini_structured",
    )

    # 1. Patient passing everything still blocked into NEEDS_REVIEW with score=None because criteria are AI-unverified
    passing_patient = PatientScreeningInput(
        age=60,
        cancer_stage="Stage IV (Oligometastatic)",
        ecog_score=0,
        egfr_ml_min=85.0,
        has_active_brain_mets=False,
        has_stable_brain_mets=False,
    )
    res_unverified = evaluate_patient_against_protocol(passing_patient, proto)
    assert res_unverified.match_status == "REQUIRES_REVIEW"
    assert res_unverified.evaluation_state == "NEEDS_REVIEW"
    assert res_unverified.match_score_pct is None
    assert res_unverified.has_unverified_protocol_criteria is True

    # 2. Patient failing mandatory hard rule (active CNS mets) even on AI-unverified protocol -> NOT_ELIGIBLE / INELIGIBLE
    failing_patient = PatientScreeningInput(
        age=60,
        cancer_stage="Stage IV (Oligometastatic)",
        ecog_score=0,
        egfr_ml_min=85.0,
        has_active_brain_mets=True,
        has_stable_brain_mets=False,
    )
    res_fail = evaluate_patient_against_protocol(failing_patient, proto)
    assert res_fail.match_status == "NOT_ELIGIBLE"
    assert res_fail.evaluation_state == "INELIGIBLE"


# ── 5. Legacy DuckDB Migration Compatibility ─────────────────────────────────

def test_legacy_unprovenanced_uploaded_protocol_normalizes_to_needs_review():
    legacy_proto = ClinicalTrialProtocol(
        protocol_id="PS-EXT-LEGACY-001",
        title="Legacy Pre-Provenance Uploaded Trial",
        eligibility=ProtocolEligibilityCriteria(
            structured_filters={"min_egfr": 60.0, "max_ecog": 1},
            criteria=[],
        ),
        extraction_status="extracted",
    )
    normalized = normalize_uploaded_protocol_record(legacy_proto)
    assert normalized.eligibility.has_unverified_criteria is True
    assert len(normalized.eligibility.criteria) == 2
    assert all(c.source_type == "UNKNOWN" for c in normalized.eligibility.criteria)
    assert all(c.review_status == "NEEDS_REVIEW" for c in normalized.eligibility.criteria)

    candidate = PatientScreeningInput(age=58, cancer_stage="Stage IV", ecog_score=0, egfr_ml_min=80.0)
    match = evaluate_patient_against_protocol(candidate, normalized)
    assert match.match_status == "REQUIRES_REVIEW"
    assert match.evaluation_state == "NEEDS_REVIEW"
    assert match.match_score_pct is None


# ── 6. Full E2E Integration Flow: Upload -> Review -> Verify -> Screen -> Export

def test_full_end_to_end_upload_human_verification_screening_audit_and_export():
    doc_tok = _signin("elena.vance@novartis.com", "Novartis2026!")
    pat_tok = _signin("john.miller@patient.org", "Patient2026!")
    doc_headers = {"Authorization": f"Bearer {doc_tok}"}
    pat_headers = {"Authorization": f"Bearer {pat_tok}"}

    # 1. Upload PDF with conflicting eGFR cutoffs & explicit Stage IV + ECOG <= 1 + CNS rule
    unique_tag = uuid.uuid4().hex[:6].upper()
    pdf_bytes = _build_pdf_bytes([[
        f"Phase II Open-Label Study {unique_tag}",
        "Inclusion Criteria:",
        "1. Adults age >= 18 years with Stage IV (Oligometastatic) NSCLC.",
        "2. ECOG performance status <= 1 and renal eGFR >= 60 mL/min.",
        "3. Cohort B permitted with CrCl >= 45 mL/min.",
        "Exclusion Criteria:",
        "1. Active CNS metastases (stable treated lesions permitted).",
    ]])

    up_resp = client.post(
        "/api/v1/protocol/upload",
        headers=doc_headers,
        files={"file": (f"e2e_{unique_tag.lower()}.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_resp.status_code == 200
    uploaded = up_resp.json()
    proto_id = uploaded["protocol_id"]
    assert uploaded["eligibility"]["has_conflicting_criteria"] is True
    assert "min_egfr" not in uploaded["eligibility"]["structured_filters"]

    try:
        # 2. Before verification, screening patient returns REQUIRES_REVIEW & score=None
        pre_screen = client.post(
            "/api/v1/patient/screen-eligibility",
            headers=pat_headers,
            json={
                "age": 61,
                "primary_cancer_type": "NSCLC",
                "cancer_stage": "Stage IV (Oligometastatic)",
                "ecog_score": 1,
                "egfr_ml_min": 52.0,
                "has_active_brain_mets": False,
                "has_stable_brain_mets": True,
            },
        )
        assert pre_screen.status_code == 200
        pre_match = next(m for m in pre_screen.json()["matches"] if m["protocol_id"] == proto_id)
        assert pre_match["match_status"] == "REQUIRES_REVIEW"
        assert pre_match["evaluation_state"] == "NEEDS_REVIEW"
        assert pre_match["match_score_pct"] is None
        assert pre_match["has_conflicting_protocol_criteria"] is True

        # 3. Patient role cannot call criteria verification endpoint (403)
        pat_verify = client.post(
            f"/api/v1/protocol/{proto_id}/criteria/verify",
            headers=pat_headers,
            json={"structured_filters": {"min_egfr": 45.0, "max_ecog": 1}},
        )
        assert pat_verify.status_code == 403

        # 4. Doctor verifies and resolves eGFR threshold to >= 45 mL/min
        ver_filters = dict(uploaded["eligibility"]["structured_filters"])
        ver_filters["min_egfr"] = 45.0
        ver_resp = client.post(
            f"/api/v1/protocol/{proto_id}/criteria/verify",
            headers=doc_headers,
            json={
                "structured_filters": ver_filters,
                "notes": "Verified against protocol amendment clarifying Cohort B eGFR >= 45.",
            },
        )
        assert ver_resp.status_code == 200
        verified = ver_resp.json()
        assert verified["extraction_status"] == "human_verified"
        assert verified["eligibility"]["has_unverified_criteria"] is False
        assert verified["eligibility"]["has_conflicting_criteria"] is False
        assert verified["eligibility"]["structured_filters"]["min_egfr"] == 45.0
        assert verified["eligibility"]["criteria_verified_by"] == "elena.vance@novartis.com"
        assert all(c["source_type"] == "HUMAN_VERIFIED" and c["review_status"] == "VERIFIED" for c in verified["eligibility"]["criteria"])

        # 5. Re-screen same patient -> now matches with HUMAN_VERIFIED criteria!
        post_screen = client.post(
            "/api/v1/patient/screen-eligibility",
            headers=pat_headers,
            json={
                "age": 61,
                "primary_cancer_type": "NSCLC",
                "cancer_stage": "Stage IV (Oligometastatic)",
                "ecog_score": 1,
                "egfr_ml_min": 52.0,
                "has_active_brain_mets": False,
                "has_stable_brain_mets": True,
            },
        )
        assert post_screen.status_code == 200
        post_match = next(m for m in post_screen.json()["matches"] if m["protocol_id"] == proto_id)
        assert post_match["match_status"] == "PRELIMINARY_MATCH"
        assert post_match["evaluation_state"] == "ELIGIBLE"
        assert post_match["match_score_pct"] == 100.0
        assert post_match["has_unverified_protocol_criteria"] is False

        # 6. Audit ledger records verification event & cryptographic chain stays valid
        chain_resp = client.get("/api/v1/audit/verify", headers=doc_headers)
        assert chain_resp.status_code == 200
        assert chain_resp.json()["valid"] is True

        events_resp = client.get("/api/v1/audit/logs?limit=25", headers=doc_headers)
        assert events_resp.status_code == 200
        assert any(
            e["event_type"] == "PROTOCOL_CRITERIA_VERIFIED" and proto_id in e["details"]
            for e in events_resp.json()
        )

        # 7. Export PDF Dossier works safely even when visits=[] and study_duration_weeks=None
        exp_resp = client.post(
            "/api/v1/protocol/export-dossier",
            headers=doc_headers,
            json={"protocol": verified, "funnel_data": None, "total_cohort_size": 10000, "applied_amendment_ids": []},
        )
        assert exp_resp.status_code == 200
        assert exp_resp.content.startswith(b"%PDF")
        pdf_doc = fitz.open(stream=exp_resp.content, filetype="pdf")
        pdf_text = "\n".join(p.get_text() for p in pdf_doc).replace("\u00a0", " ")
        pdf_doc.close()
        assert proto_id in pdf_text
        assert "None Weeks" not in pdf_text
    finally:
        with db_client.transaction() as tx:
            tx.execute("DELETE FROM uploaded_protocols WHERE protocol_id = ?", (proto_id,))


# ── 7. Final Hardening Fixes: ECOG Phrase, Unmarked SoA, Adolescent Age, Patch Remove & Optimizer Persist

def test_ecog_phrase_0_or_1_and_exclusion_ge2_no_false_conflict():
    pdf_bytes = _build_pdf_bytes([[
        "Phase II Oncology Protocol ECOG Phrase Check",
        "Inclusion Criteria:",
        "1. ECOG performance status of 0 or 1 and age >= 18 years.",
        "Exclusion Criteria:",
        "1. ECOG performance status >= 2.",
        "Schedule of Assessments:",
        "Visit 1 (Screening) - Week -1: Informed Consent Only",
        "Cycle 1 Day 1 - Week 0: IV Infusion",
        "End of Treatment - Week 12: Informed Consent Review",
    ]])
    parsed = ProtocolPDFParser().parse(pdf_bytes, "ecog_phrase_and_soa.pdf")
    filters = parsed.eligibility.structured_filters
    assert filters["max_ecog"] == 1
    assert parsed.eligibility.has_conflicting_criteria is False

    # Visit with "Informed Consent Only" must NOT silently inject "Vital Signs"
    by_visit = {v.visit_name: v for v in parsed.visits}
    screening = next(v for name, v in by_visit.items() if "Screening" in name)
    assert all(p.name != "Vital Signs & Anthropometrics" for p in screening.procedures)


def test_pediatric_patient_age_screening_and_remove_patch_without_filter_key():
    doc_tok = _signin("elena.vance@novartis.com", "Novartis2026!")
    pat_tok = _signin("john.miller@patient.org", "Patient2026!")
    doc_headers = {"Authorization": f"Bearer {doc_tok}"}
    pat_headers = {"Authorization": f"Bearer {pat_tok}"}

    pdf_bytes = _build_pdf_bytes([[
        "Phase II Adolescent & Adult Sarcoma Protocol",
        "Inclusion Criteria:",
        "1. Age >= 12 and <= 39 years.",
        "2. ECOG <= 1 and eGFR >= 60 mL/min.",
        "Exclusion Criteria:",
        "1. Active brain metastases (stable treated lesions permitted).",
    ]])
    up_resp = client.post(
        "/api/v1/protocol/upload",
        headers=doc_headers,
        files={"file": ("adolescent_trial.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_resp.status_code == 200
    proto_id = up_resp.json()["protocol_id"]

    try:
        # Remove CRIT-EGFR via patch WITHOUT passing filter_key -> must also remove min_egfr from structured_filters
        rem_resp = client.post(
            f"/api/v1/protocol/{proto_id}/criteria/verify",
            headers=doc_headers,
            json={"criteria": [{"criterion_id": "CRIT-EGFR", "action": "remove"}]},
        )
        assert rem_resp.status_code == 200
        verified_proto = rem_resp.json()
        assert "min_egfr" not in verified_proto["eligibility"]["structured_filters"]
        assert verified_proto["eligibility"]["structured_filters"]["min_age"] == 12
        assert verified_proto["eligibility"]["structured_filters"]["max_age"] == 39

        # Patient age=15 must be accepted (HTTP 200) and evaluate adolescent trial as ELIGIBLE
        scr_resp = client.post(
            "/api/v1/patient/screen-eligibility",
            headers=pat_headers,
            json={
                "age": 15,
                "cancer_stage": "Stage IV (Oligometastatic)",
                "ecog_score": 0,
                "egfr_ml_min": 50.0,
                "has_active_brain_mets": False,
                "has_stable_brain_mets": False,
            },
        )
        assert scr_resp.status_code == 200
        ado_match = next(m for m in scr_resp.json()["matches"] if m["protocol_id"] == proto_id)
        assert ado_match["evaluation_state"] == "ELIGIBLE"
        assert ado_match["match_score_pct"] == 100.0
    finally:
        with db_client.transaction() as tx:
            tx.execute("DELETE FROM uploaded_protocols WHERE protocol_id = ?", (proto_id,))


def test_optimizer_amendment_persists_back_to_uploaded_protocol_in_duckdb():
    doc_tok = _signin("elena.vance@novartis.com", "Novartis2026!")
    doc_headers = {"Authorization": f"Bearer {doc_tok}"}

    pdf_bytes = _build_pdf_bytes([[
        "Phase III Renal-Restrictive Study Persist Check",
        "Inclusion Criteria:",
        "1. Age >= 18 years with Stage IV NSCLC.",
        "2. ECOG <= 1 and eGFR >= 60 mL/min.",
        "Exclusion Criteria:",
        "1. Active brain metastases.",
    ]])
    up_resp = client.post(
        "/api/v1/protocol/upload",
        headers=doc_headers,
        files={"file": ("amend_persist.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_resp.status_code == 200
    uploaded = up_resp.json()
    proto_id = uploaded["protocol_id"]

    try:
        amend_resp = client.post(
            "/api/v1/optimizer/apply-amendment",
            headers=doc_headers,
            json={"protocol": uploaded, "amendment_id": "AMD-01"},
        )
        assert amend_resp.status_code == 200
        assert amend_resp.json()["eligibility"]["structured_filters"]["min_egfr"] == 50.0

        list_resp = client.get("/api/v1/protocol/uploaded", headers=doc_headers)
        assert list_resp.status_code == 200
        stored = next(p for p in list_resp.json() if p["protocol_id"] == proto_id)
        assert stored["eligibility"]["structured_filters"]["min_egfr"] == 50.0
    finally:
        with db_client.transaction() as tx:
            tx.execute("DELETE FROM uploaded_protocols WHERE protocol_id = ?", (proto_id,))
