"""
ProtocolShield Clinical Extraction Accuracy, Provenance & Screening Safety Regression Suite
Tests every safety guarantee introduced to eliminate invented defaults and ensure
transparent provenance, ambiguity flagging, and human verification before clinical screening.
"""
import json
import uuid
from unittest.mock import patch
import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.db.duckdb_client import db_client
from app.engine.pdf_parser import ProtocolPDFParser
from app.engine.cohort_simulator import CohortSimulationEngine
from app.engine.optimizer_engine import AmendmentValidationError, protocol_optimizer
from app.models.patient import CohortFilterCriteria
from app.models.protocol import ClinicalTrialProtocol, ProtocolEligibilityCriteria, StructuredCriterion
from app.models.amendment import ProtocolAmendmentProposal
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

    # 2. Patient failing an UNVERIFIED AI CNS rule on unverified protocol -> NEEDS_REVIEW (NEVER INELIGIBLE)
    failing_patient = PatientScreeningInput(
        age=60,
        cancer_stage="Stage IV (Oligometastatic)",
        ecog_score=0,
        egfr_ml_min=85.0,
        has_active_brain_mets=True,
        has_stable_brain_mets=False,
    )
    res_unverified_fail = evaluate_patient_against_protocol(failing_patient, proto)
    assert res_unverified_fail.match_status == "REQUIRES_REVIEW"
    assert res_unverified_fail.evaluation_state == "NEEDS_REVIEW"
    assert res_unverified_fail.match_score_pct is None
    assert "unverified" in res_unverified_fail.match_explanation.lower()
    cns_check = next(c for c in res_unverified_fail.criteria_breakdown if "cns" in c.criterion.lower() or "brain" in c.criterion.lower())
    assert cns_check.evaluation_state == "NEEDS_REVIEW"

    # 3. Once criteria ARE human-verified, mandatory hard rule failure overrides high score -> NOT_ELIGIBLE / INELIGIBLE
    verified_proto = ClinicalTrialProtocol(
        protocol_id="PS-EXT-VERIFIED-TEST-01",
        title="Verified Uploaded Protocol",
        phase="Phase II",
        indication="NSCLC",
        eligibility=ProtocolEligibilityCriteria(
            inclusion_criteria=["Age >= 18", "ECOG <= 1", "eGFR >= 50"],
            exclusion_criteria=["Active brain metastases excluded"],
            structured_filters={
                "min_age": 18,
                "max_ecog": 1,
                "min_egfr": 50.0,
                "exclude_active_brain_mets": True,
                "allow_stable_brain_mets": True,
            },
            criteria=[
                StructuredCriterion(
                    criterion_id="CRIT-EGFR",
                    description="eGFR >= 50 mL/min",
                    clinical_parameter="egfr_ml_min",
                    comparator=">=",
                    threshold=50.0,
                    source_type="HUMAN_VERIFIED",
                    extraction_method="human_review",
                    validation_status="VALIDATED",
                    review_status="VERIFIED",
                    verified_by="elena.vance@novartis.com",
                    verified_by_role="doctor",
                    verified_at="2026-11-29T10:00:00Z",
                ),
                StructuredCriterion(
                    criterion_id="CRIT-CNS",
                    criterion_type="EXCLUSION",
                    description="Active brain metastases excluded",
                    clinical_parameter="has_active_brain_mets",
                    comparator="!=",
                    threshold=True,
                    source_type="HUMAN_VERIFIED",
                    extraction_method="human_review",
                    validation_status="VALIDATED",
                    review_status="VERIFIED",
                    verified_by="elena.vance@novartis.com",
                    verified_by_role="doctor",
                    verified_at="2026-11-29T10:00:00Z",
                ),
            ],
            has_unverified_criteria=False,
            criteria_verified_by="elena.vance@novartis.com",
            criteria_verified_at="2026-11-29T10:00:00Z",
        ),
        extraction_status="human_verified",
    )
    res_verified_fail = evaluate_patient_against_protocol(failing_patient, verified_proto)
    assert res_verified_fail.match_status == "NOT_ELIGIBLE"
    assert res_verified_fail.evaluation_state == "INELIGIBLE"
    assert "preliminary" in res_verified_fail.match_explanation.lower()
    assert "not a final investigator decision" in res_verified_fail.match_explanation.lower()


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


# ── 8. API Screening Safety Precedence With Unverified vs Verified Criteria ──

def _insert_temp_uploaded_protocol(proto: ClinicalTrialProtocol) -> None:
    with db_client.transaction() as tx:
        tx.execute(
            "DELETE FROM uploaded_protocols WHERE protocol_id = ?",
            (proto.protocol_id,),
        )
        tx.execute(
            """
            INSERT INTO uploaded_protocols (protocol_id, data_json, uploaded_by, uploaded_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (
                proto.protocol_id,
                proto.model_dump_json(),
                "test_suite@protocolshield.ai",
            ),
        )


def _cleanup_temp_uploaded_protocol(proto_id: str) -> None:
    with db_client.transaction() as tx:
        tx.execute("DELETE FROM uploaded_protocols WHERE protocol_id = ?", (proto_id,))


def _base_patient_payload(**overrides) -> dict:
    payload = {
        "age": 60,
        "cancer_stage": "Stage IV (Oligometastatic)",
        "ecog_score": 0,
        "egfr_ml_min": 80.0,
        "has_active_brain_mets": False,
        "has_stable_brain_mets": False,
        "has_active_autoimmune": False,
    }
    payload.update(overrides)
    return payload


def test_api_screening_safety_matrix_across_unverified_verified_and_missing_states():
    pat_tok = _signin("john.miller@patient.org", "Patient2026!")
    pat_headers = {"Authorization": f"Bearer {pat_tok}"}

    suffix = uuid.uuid4().hex[:6].upper()
    pids = {
        "unverified_cns": f"PS-TST-UCNS-{suffix}",
        "unverified_renal": f"PS-TST-UREN-{suffix}",
        "verified_mand": f"PS-TST-VMND-{suffix}",
        "verified_missing": f"PS-TST-VMIS-{suffix}",
        "mixed_ver_unver": f"PS-TST-MXVU-{suffix}",
        "conflicting": f"PS-TST-CONF-{suffix}",
        "empty": f"PS-TST-EMPT-{suffix}",
    }

    p_unverified_cns = ClinicalTrialProtocol(
        protocol_id=pids["unverified_cns"],
        title="Unverified AI CNS Trial",
        phase="Phase II",
        indication="NSCLC",
        eligibility=ProtocolEligibilityCriteria(
            structured_filters={"min_egfr": 50.0, "exclude_active_brain_mets": True},
            criteria=[
                StructuredCriterion(
                    criterion_id="CRIT-EGFR",
                    description="eGFR >= 50 mL/min",
                    clinical_parameter="egfr_ml_min",
                    comparator=">=",
                    threshold=50.0,
                    source_type="HUMAN_VERIFIED",
                    validation_status="VALIDATED",
                    review_status="VERIFIED",
                    verified_by="elena.vance@novartis.com",
                    verified_by_role="doctor",
                    verified_at="2026-11-29T00:00:00Z",
                ),
                StructuredCriterion(
                    criterion_id="CRIT-CNS",
                    criterion_type="EXCLUSION",
                    description="Active brain metastases excluded",
                    clinical_parameter="has_active_brain_mets",
                    comparator="!=",
                    threshold=True,
                    source_type="AI_EXTRACTED",
                    extraction_method="gemini_ai",
                    validation_status="AI_EXTRACTED",
                    review_status="NEEDS_REVIEW",
                ),
            ],
            has_unverified_criteria=True,
        ),
        extraction_status="gemini_structured",
    )

    p_unverified_renal = ClinicalTrialProtocol(
        protocol_id=pids["unverified_renal"],
        title="Unverified AI Renal Trial",
        phase="Phase II",
        indication="NSCLC",
        eligibility=ProtocolEligibilityCriteria(
            structured_filters={"min_egfr": 65.0},
            criteria=[
                StructuredCriterion(
                    criterion_id="CRIT-EGFR",
                    description="eGFR >= 65 mL/min",
                    clinical_parameter="egfr_ml_min",
                    comparator=">=",
                    threshold=65.0,
                    source_type="AI_EXTRACTED",
                    extraction_method="gemini_ai",
                    validation_status="AI_EXTRACTED",
                    review_status="NEEDS_REVIEW",
                ),
            ],
            has_unverified_criteria=True,
        ),
        extraction_status="gemini_structured",
    )

    p_verified_mand = ClinicalTrialProtocol(
        protocol_id=pids["verified_mand"],
        title="Verified Mandatory Cutoff Trial",
        phase="Phase III",
        indication="NSCLC",
        eligibility=ProtocolEligibilityCriteria(
            structured_filters={"min_age": 18, "min_egfr": 75.0},
            criteria=[
                StructuredCriterion(
                    criterion_id="CRIT-AGE",
                    description="Age >= 18",
                    clinical_parameter="age",
                    comparator=">=",
                    threshold=18,
                    source_type="HUMAN_VERIFIED",
                    validation_status="VALIDATED",
                    review_status="VERIFIED",
                    verified_by="elena.vance@novartis.com",
                    verified_by_role="doctor",
                    verified_at="2026-11-29T00:00:00Z",
                ),
                StructuredCriterion(
                    criterion_id="CRIT-EGFR",
                    description="eGFR >= 75 mL/min",
                    clinical_parameter="egfr_ml_min",
                    comparator=">=",
                    threshold=75.0,
                    source_type="HUMAN_VERIFIED",
                    validation_status="VALIDATED",
                    review_status="VERIFIED",
                    verified_by="elena.vance@novartis.com",
                    verified_by_role="doctor",
                    verified_at="2026-11-29T00:00:00Z",
                ),
            ],
            has_unverified_criteria=False,
            criteria_verified_by="elena.vance@novartis.com",
            criteria_verified_at="2026-11-29T00:00:00Z",
        ),
        extraction_status="human_verified",
    )

    p_verified_missing = ClinicalTrialProtocol(
        protocol_id=pids["verified_missing"],
        title="Verified Missing Info Trial",
        phase="Phase III",
        indication="NSCLC",
        eligibility=ProtocolEligibilityCriteria(
            structured_filters={"min_egfr": 50.0, "min_anc": 1500.0},
            criteria=[
                StructuredCriterion(
                    criterion_id="CRIT-EGFR",
                    description="eGFR >= 50 mL/min",
                    clinical_parameter="egfr_ml_min",
                    comparator=">=",
                    threshold=50.0,
                    source_type="HUMAN_VERIFIED",
                    validation_status="VALIDATED",
                    review_status="VERIFIED",
                    verified_by="elena.vance@novartis.com",
                    verified_by_role="doctor",
                    verified_at="2026-11-29T00:00:00Z",
                ),
                StructuredCriterion(
                    criterion_id="CRIT-ANC",
                    criterion_type="INCLUSION",
                    description="Absolute Neutrophil Count >= 1500 /uL",
                    clinical_parameter="anc_cells_ul",
                    comparator=">=",
                    threshold=1500.0,
                    unit="/uL",
                    source_type="HUMAN_VERIFIED",
                    validation_status="VALIDATED",
                    review_status="VERIFIED",
                    verified_by="elena.vance@novartis.com",
                    verified_by_role="doctor",
                    verified_at="2026-11-29T00:00:00Z",
                ),
            ],
            has_unverified_criteria=False,
            criteria_verified_by="elena.vance@novartis.com",
            criteria_verified_at="2026-11-29T00:00:00Z",
        ),
        extraction_status="human_verified",
    )

    p_mixed = ClinicalTrialProtocol(
        protocol_id=pids["mixed_ver_unver"],
        title="Mixed Verified Failure and Unverified Rule Trial",
        phase="Phase II",
        indication="NSCLC",
        eligibility=ProtocolEligibilityCriteria(
            structured_filters={"max_ecog": 1, "min_egfr": 50.0},
            criteria=[
                StructuredCriterion(
                    criterion_id="CRIT-ECOG",
                    description="ECOG <= 1",
                    clinical_parameter="ecog_score",
                    comparator="<=",
                    threshold=1,
                    source_type="HUMAN_VERIFIED",
                    validation_status="VALIDATED",
                    review_status="VERIFIED",
                    verified_by="elena.vance@novartis.com",
                    verified_by_role="doctor",
                    verified_at="2026-11-29T00:00:00Z",
                ),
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
                ),
            ],
            has_unverified_criteria=True,
        ),
        extraction_status="partial_extraction",
    )

    p_conflicting = ClinicalTrialProtocol(
        protocol_id=pids["conflicting"],
        title="Conflicting Criteria Trial",
        phase="Phase II",
        indication="NSCLC",
        eligibility=ProtocolEligibilityCriteria(
            structured_filters={},
            criteria=[
                StructuredCriterion(
                    criterion_id="CRIT-EGFR",
                    criterion_type="CONFLICT",
                    description="Conflicting renal clearance (eGFR) thresholds detected",
                    clinical_parameter="egfr_ml_min",
                    comparator=">=",
                    threshold=None,
                    source_type="PDF_EXTRACTED",
                    source_page=2,
                    validation_status="NEEDS_REVIEW",
                    review_status="AMBIGUOUS",
                    conflict_details="Conflicting renal eGFR cutoffs detected: 45, 60 mL/min.",
                ),
            ],
            has_conflicting_criteria=True,
            has_unverified_criteria=True,
        ),
        extraction_status="partial_extraction",
    )

    p_empty = ClinicalTrialProtocol(
        protocol_id=pids["empty"],
        title="No Usable Extracted Criteria Trial",
        phase="Phase I",
        indication="NSCLC",
        eligibility=ProtocolEligibilityCriteria(structured_filters={}, criteria=[]),
        extraction_status="partial_extraction",
    )

    all_protos = [
        p_unverified_cns,
        p_unverified_renal,
        p_verified_mand,
        p_verified_missing,
        p_mixed,
        p_conflicting,
        p_empty,
    ]
    for pr in all_protos:
        _insert_temp_uploaded_protocol(pr)

    try:
        # Run 1: Passes verified eGFR>=50 on unverified_cns while failing unverified CNS;
        # fails unverified renal (<65), verified renal (<60), and verified ECOG=2
        resp1 = client.post(
            "/api/v1/patient/screen-eligibility",
            headers=pat_headers,
            json=_base_patient_payload(ecog_score=2, egfr_ml_min=55.0, has_active_brain_mets=True),
        )
        assert resp1.status_code == 200, resp1.text
        matches1 = {m["protocol_id"]: m for m in resp1.json()["matches"]}

        # Case 1: Fails unverified CNS criterion -> MUST NOT be INELIGIBLE
        m_ucns = matches1[pids["unverified_cns"]]
        assert m_ucns["match_status"] == "REQUIRES_REVIEW"
        assert m_ucns["evaluation_state"] == "NEEDS_REVIEW"
        assert m_ucns["match_score_pct"] is None
        assert "unverified" in m_ucns["match_explanation"].lower()
        assert "cannot establish" in m_ucns["match_explanation"].lower() or "never establish" in m_ucns["match_explanation"].lower()

        # Case 2: Fails unverified renal criterion -> MUST NOT be INELIGIBLE
        m_uren = matches1[pids["unverified_renal"]]
        assert m_uren["match_status"] == "REQUIRES_REVIEW"
        assert m_uren["evaluation_state"] == "NEEDS_REVIEW"
        assert m_uren["match_score_pct"] is None
        assert "renal" in m_uren["match_explanation"].lower()
        assert "unverified" in m_uren["match_explanation"].lower()

        # Case 3: Fails verified mandatory criterion -> INELIGIBLE (preliminary)
        m_vmnd = matches1[pids["verified_mand"]]
        assert m_vmnd["match_status"] == "NOT_ELIGIBLE"
        assert m_vmnd["evaluation_state"] == "INELIGIBLE"
        assert "preliminary" in m_vmnd["match_explanation"].lower()
        assert "not a final investigator decision" in m_vmnd["match_explanation"].lower()

        # Case 5: Both verified ECOG failure AND unrelated unverified eGFR rule
        m_mixed = matches1[pids["mixed_ver_unver"]]
        assert m_mixed["match_status"] == "NOT_ELIGIBLE"
        assert m_mixed["evaluation_state"] == "INELIGIBLE"
        assert m_mixed["has_unverified_protocol_criteria"] is True
        assert "ecog" in m_mixed["match_explanation"].lower()
        assert "unverified" in m_mixed["match_explanation"].lower()

        # Case 6: Conflicting criteria with empty structured_filters -> NEEDS_REVIEW (not INSUFFICIENT_INFORMATION)
        m_conf = matches1[pids["conflicting"]]
        assert m_conf["match_status"] == "REQUIRES_REVIEW"
        assert m_conf["evaluation_state"] == "NEEDS_REVIEW"
        assert m_conf["has_conflicting_protocol_criteria"] is True
        assert "conflict" in m_conf["match_explanation"].lower()

        # Case 7: No usable extracted criteria -> INSUFFICIENT_INFORMATION
        m_empt = matches1[pids["empty"]]
        assert m_empt["match_status"] == "REQUIRES_REVIEW"
        assert m_empt["evaluation_state"] == "INSUFFICIENT_INFORMATION"
        assert m_empt["match_score_pct"] is None
        assert "no usable" in m_empt["match_explanation"].lower()

        # Run 2: Passes verified eGFR (85) but missing patient CNS status (None) -> INSUFFICIENT_INFORMATION
        resp2 = client.post(
            "/api/v1/patient/screen-eligibility",
            headers=pat_headers,
            json=_base_patient_payload(ecog_score=0, egfr_ml_min=85.0, has_active_brain_mets=None),
        )
        assert resp2.status_code == 200, resp2.text
        matches2 = {m["protocol_id"]: m for m in resp2.json()["matches"]}
        m_vmis = matches2[pids["verified_missing"]]
        assert m_vmis["match_status"] == "REQUIRES_REVIEW"
        assert m_vmis["evaluation_state"] == "INSUFFICIENT_INFORMATION"
        assert m_vmis["match_score_pct"] is None
        assert "insufficient patient information" in m_vmis["match_explanation"].lower()
    finally:
        for pid in pids.values():
            _cleanup_temp_uploaded_protocol(pid)


# ── 8. Amendment Threshold Fidelity, Review Integrity & Atomic Persistence ───

def test_amendment_uses_explicit_proposal_preserves_custom_thresholds_and_requires_human_approval():
    doc_tok = _signin("elena.vance@novartis.com", "Novartis2026!")
    doc_headers = {"Authorization": f"Bearer {doc_tok}"}

    sample = client.get("/api/v1/protocol/sample").json()

    # 1. Explicit non-default proposal threshold (min_egfr = 45.0) is respected, NOT hardcoded 50.0
    custom_proposal = ProtocolAmendmentProposal(
        amendment_id="AMD-01",
        category="RENAL_FUNCTION",
        title="Custom Renal Calibration eGFR 45",
        target_section="Section 4.2.1",
        current_clause="eGFR >= 60 mL/min",
        proposed_clause="Adequate renal function defined as eGFR >= 45 mL/min/1.73m2 per clinical pharmacologist review.",
        clinical_evidence_rationale="Custom explicit threshold test.",
        regulatory_precedent="FDA Renal Guidance",
        candidate_yield_lift=5,
        yield_lift_percentage=5.0,
        pbi_reduction_points=0.0,
        estimated_accrual_acceleration_months=1.0,
        projected_sponsor_cost_savings_usd=0.0,
        health_equity_diversity_impact="Test impact",
        safety_guardrail_conditions=["Monitor creatinine"],
        filter_mutations={"min_egfr": 45.0},
        is_recommended=True,
    )
    resp_custom = client.post(
        "/api/v1/optimizer/apply-amendment",
        headers=doc_headers,
        json={
            "protocol": sample,
            "amendment_id": "AMD-01",
            "approved_proposal": custom_proposal.model_dump(),
            "human_approved": False,
        },
    )
    assert resp_custom.status_code == 200, resp_custom.text
    updated = resp_custom.json()
    assert updated["eligibility"]["structured_filters"]["min_egfr"] == 45.0
    egfr_crit = next(c for c in updated["eligibility"]["criteria"] if c["criterion_id"] == "CRIT-EGFR")
    assert egfr_crit["threshold"] == 45.0
    assert "45" in egfr_crit["description"]
    # AI/programmatic amendment must NOT auto-mark HUMAN_VERIFIED / VERIFIED / VALIDATED
    assert egfr_crit["source_type"] == "AI_EXTRACTED"
    assert egfr_crit["review_status"] == "NEEDS_REVIEW"
    assert egfr_crit["validation_status"] == "AI_EXTRACTED"
    assert egfr_crit["verified_by"] is None
    assert egfr_crit["amendment_id"] == "AMD-01"
    assert egfr_crit["proposal_source"] == "APPROVED_PROPOSAL"
    assert updated["persistence_status"] == "session_only_template"
    assert updated["persisted_to_db"] is False

    # 2. Missing threshold in approved proposal MUST fail validation (422) and preserve original criterion
    bad_proposal = custom_proposal.model_copy(update={"filter_mutations": {}})
    resp_invalid = client.post(
        "/api/v1/optimizer/apply-amendment",
        headers=doc_headers,
        json={
            "protocol": sample,
            "amendment_id": "AMD-01",
            "approved_proposal": bad_proposal.model_dump(),
        },
    )
    assert resp_invalid.status_code == 422

    with pytest.raises(AmendmentValidationError):
        protocol_optimizer.apply_amendment_to_protocol(
            ClinicalTrialProtocol(**sample),
            "AMD-01",
            approved_proposal=custom_proposal.model_copy(update={"filter_mutations": {"min_egfr": -10}}),
        )

    # 3. Explicit authorized human approval records reviewer identity and approval timestamp
    resp_approved = client.post(
        "/api/v1/optimizer/apply-amendment",
        headers=doc_headers,
        json={
            "protocol": sample,
            "amendment_id": "AMD-01",
            "approved_proposal": custom_proposal.model_dump(),
            "human_approved": True,
        },
    )
    assert resp_approved.status_code == 200, resp_approved.text
    approved_proto = resp_approved.json()
    approved_crit = next(c for c in approved_proto["eligibility"]["criteria"] if c["criterion_id"] == "CRIT-EGFR")
    assert approved_crit["source_type"] == "HUMAN_VERIFIED"
    assert approved_crit["review_status"] == "VERIFIED"
    assert approved_crit["validation_status"] == "VALIDATED"
    assert approved_crit["verified_by"] == "elena.vance@novartis.com"
    assert approved_crit["verified_at"] is not None
    assert approved_proto["amendment_history"][-1]["human_approved"] is True
    assert approved_proto["amendment_history"][-1]["approval_timestamp"] is not None


def test_amendment_duckdb_persistence_failure_rolls_back_atomically_and_returns_500():
    doc_tok = _signin("elena.vance@novartis.com", "Novartis2026!")
    doc_headers = {"Authorization": f"Bearer {doc_tok}"}

    proto_id = f"PS-TST-TX-{uuid.uuid4().hex[:6].upper()}"
    uploaded_proto = ClinicalTrialProtocol(
        protocol_id=proto_id,
        title="Transactional Rollback Integrity Study",
        phase="Phase II",
        indication="NSCLC",
        eligibility=ProtocolEligibilityCriteria(
            inclusion_criteria=["Age >= 18", "eGFR >= 60 mL/min"],
            exclusion_criteria=["Active brain metastases excluded"],
            structured_filters={"min_age": 18, "min_egfr": 60.0},
            criteria=[
                StructuredCriterion(
                    criterion_id="CRIT-EGFR",
                    description="eGFR >= 60 mL/min",
                    clinical_parameter="egfr_ml_min",
                    comparator=">=",
                    threshold=60.0,
                    source_type="HUMAN_VERIFIED",
                    validation_status="VALIDATED",
                    review_status="VERIFIED",
                    verified_by="elena.vance@novartis.com",
                    verified_by_role="doctor",
                    verified_at="2026-11-29T00:00:00Z",
                ),
            ],
        ),
        extraction_status="human_verified",
    )
    _insert_temp_uploaded_protocol(uploaded_proto)

    try:
        # Simulate audit insert failure INSIDE shared DuckDB transaction after UPDATE uploaded_protocols
        with patch("app.api.routes_audit.record_audit_event", side_effect=RuntimeError("Simulated DuckDB write error")):
            fail_resp = client.post(
                "/api/v1/optimizer/apply-amendment",
                headers=doc_headers,
                json={"protocol": uploaded_proto.model_dump(), "amendment_id": "AMD-01"},
            )
        assert fail_resp.status_code == 500

        # Protocol in DuckDB must remain unchanged (min_egfr == 60.0, rolled back!)
        stored_list = client.get("/api/v1/protocol/uploaded", headers=doc_headers).json()
        stored = next(p for p in stored_list if p["protocol_id"] == proto_id)
        assert stored["eligibility"]["structured_filters"]["min_egfr"] == 60.0

        # No false success PROTOCOL_AMENDMENT_APPLIED audit event may exist for proto_id
        with db_client.transaction() as tx:
            aud_rows = tx.execute(
                "SELECT action, resource_id FROM audit_logs WHERE resource_id = ? AND action = 'PROTOCOL_AMENDMENT_APPLIED'",
                (proto_id,),
            ).fetchall()
        assert aud_rows == []

        # Audit chain integrity must remain valid
        verify_resp = client.get("/api/v1/audit/verify", headers=doc_headers)
        assert verify_resp.status_code == 200 and verify_resp.json()["valid"] is True

        # Subsequent valid amendment succeeds and persists honestly
        ok_resp = client.post(
            "/api/v1/optimizer/apply-amendment",
            headers=doc_headers,
            json={"protocol": uploaded_proto.model_dump(), "amendment_id": "AMD-01"},
        )
        assert ok_resp.status_code == 200, ok_resp.text
        ok_body = ok_resp.json()
        assert ok_body["persistence_status"] == "persisted"
        assert ok_body["persisted_to_db"] is True
        assert ok_body["eligibility"]["structured_filters"]["min_egfr"] == 50.0
        verify_after = client.get("/api/v1/audit/verify", headers=doc_headers)
        assert verify_after.status_code == 200 and verify_after.json()["valid"] is True
    finally:
        _cleanup_temp_uploaded_protocol(proto_id)


# ── Group 1 Regression Tests (C-1 through C-5) ───────────────────────────────

def test_egfr_mutation_polarity_inclusion_vs_exclusion_vs_conflict():
    # C-1a: EGFR mutation REQUIRED in inclusion must NEVER invert to target_biomarker_egfr_negative=True
    pos_pdf = _build_pdf_bytes([[
        "Phase III Study of Osimertinib in EGFR-Mutant Metastatic NSCLC",
        "Inclusion Criteria:",
        "1. Adults age >= 18 years with Stage IV NSCLC.",
        "2. Documented EGFR sensitizing mutation (EGFR exon 19 deletion or L858R).",
        "3. ECOG <= 1 and eGFR >= 50 mL/min.",
        "Exclusion Criteria:",
        "1. Active CNS metastases.",
    ]])
    pos_parsed = ProtocolPDFParser().parse(pos_pdf, "nsclc_egfr_pos.pdf")
    assert "target_biomarker_egfr_negative" not in pos_parsed.eligibility.structured_filters
    by_id_pos = {c.criterion_id: c for c in pos_parsed.eligibility.criteria}
    assert "CRIT-EGFR-POS" in by_id_pos
    assert by_id_pos["CRIT-EGFR-POS"].review_status == "NEEDS_REVIEW"
    assert pos_parsed.eligibility.has_unverified_criteria is True

    # C-1b: EGFR mutation EXCLUDED must set target_biomarker_egfr_negative=True with provenance
    neg_pdf = _build_pdf_bytes([[
        "Phase III Study of Immunotherapy in Metastatic NSCLC",
        "Inclusion Criteria:",
        "1. Adults age >= 18 years with Stage IV NSCLC.",
        "2. ECOG <= 1 and eGFR >= 50 mL/min.",
        "Exclusion Criteria:",
        "1. Documented EGFR sensitizing mutation or ALK rearrangement.",
    ]])
    neg_parsed = ProtocolPDFParser().parse(neg_pdf, "nsclc_egfr_neg.pdf")
    assert neg_parsed.eligibility.structured_filters.get("target_biomarker_egfr_negative") is True
    by_id_neg = {c.criterion_id: c for c in neg_parsed.eligibility.criteria}
    assert by_id_neg["CRIT-EGFR-WT"].source_type == "PDF_EXTRACTED"
    assert by_id_neg["CRIT-EGFR-WT"].source_page == 1

    # C-1c: Conflicting EGFR inclusion + exclusion must emit CONFLICT/AMBIGUOUS
    conf_pdf = _build_pdf_bytes([[
        "Phase III Conflicting EGFR NSCLC Protocol",
        "Inclusion Criteria:",
        "1. Must harbor EGFR exon 19 deletion mutation.",
        "Exclusion Criteria:",
        "1. Known EGFR sensitizing mutation.",
    ]])
    conf_parsed = ProtocolPDFParser().parse(conf_pdf, "nsclc_egfr_conflict.pdf")
    assert "target_biomarker_egfr_negative" not in conf_parsed.eligibility.structured_filters
    by_id_conf = {c.criterion_id: c for c in conf_parsed.eligibility.criteria}
    assert by_id_conf["CRIT-EGFR-WT"].criterion_type == "CONFLICT"
    assert by_id_conf["CRIT-EGFR-WT"].review_status == "AMBIGUOUS"


def test_total_bilirubin_units_uln_vs_mg_dl_vs_unitless_vs_conflict():
    # C-2a: Explicit x ULN must NOT be stored as mg/dL
    uln_pdf = _build_pdf_bytes([[
        "Phase III NSCLC Study",
        "Inclusion Criteria:",
        "1. Age >= 18 years, Stage IV NSCLC, ECOG <= 1.",
        "2. Total bilirubin <= 1.5 x ULN and ALT <= 2.5 x ULN.",
    ]])
    uln_parsed = ProtocolPDFParser().parse(uln_pdf, "bili_uln.pdf")
    assert "max_total_bilirubin" not in uln_parsed.eligibility.structured_filters
    assert uln_parsed.eligibility.structured_filters["max_total_bilirubin_multiplier"] == 1.5
    bili_uln = next(c for c in uln_parsed.eligibility.criteria if c.criterion_id == "CRIT-BILI")
    assert bili_uln.unit == "x ULN"
    assert bili_uln.source_page == 1

    # C-2b: Explicit mg/dL stores max_total_bilirubin
    mg_pdf = _build_pdf_bytes([[
        "Phase III NSCLC Study",
        "Inclusion Criteria:",
        "1. Age >= 18 years, Stage IV NSCLC, ECOG <= 1.",
        "2. Total bilirubin <= 1.5 mg/dL.",
    ]])
    mg_parsed = ProtocolPDFParser().parse(mg_pdf, "bili_mg.pdf")
    assert mg_parsed.eligibility.structured_filters["max_total_bilirubin"] == 1.5
    assert "max_total_bilirubin_multiplier" not in mg_parsed.eligibility.structured_filters
    bili_mg = next(c for c in mg_parsed.eligibility.criteria if c.criterion_id == "CRIT-BILI")
    assert bili_mg.unit == "mg/dL"

    # C-2c: Unitless bilirubin stays out of structured_filters and demands review
    bare_pdf = _build_pdf_bytes([[
        "Phase III NSCLC Study",
        "Inclusion Criteria:",
        "1. Age >= 18 years, Stage IV NSCLC, Total bilirubin <= 1.5.",
    ]])
    bare_parsed = ProtocolPDFParser().parse(bare_pdf, "bili_bare.pdf")
    assert "max_total_bilirubin" not in bare_parsed.eligibility.structured_filters
    assert "max_total_bilirubin_multiplier" not in bare_parsed.eligibility.structured_filters
    bili_bare = next(c for c in bare_parsed.eligibility.criteria if c.criterion_id == "CRIT-BILI")
    assert bili_bare.review_status == "NEEDS_REVIEW"
    assert bili_bare.validation_status == "AMBIGUOUS"

    # C-2d: Conflicting mg/dL vs x ULN emits CONFLICT/AMBIGUOUS
    conf_pdf = _build_pdf_bytes([[
        "Phase III NSCLC Study",
        "Inclusion Criteria:",
        "1. Total bilirubin <= 1.5 mg/dL.",
        "2. Hepatic safety: bilirubin <= 2.0 x ULN.",
    ]])
    conf_parsed = ProtocolPDFParser().parse(conf_pdf, "bili_conflict.pdf")
    assert "max_total_bilirubin" not in conf_parsed.eligibility.structured_filters
    assert "max_total_bilirubin_multiplier" not in conf_parsed.eligibility.structured_filters
    bili_conf = next(c for c in conf_parsed.eligibility.criteria if c.criterion_id == "CRIT-BILI")
    assert bili_conf.criterion_type == "CONFLICT"
    assert bili_conf.review_status == "AMBIGUOUS"


def test_pdl1_cps_never_conflated_with_tps_and_unspecified_requires_review():
    # C-3a: CPS must NOT map to min_pdl1_tps
    cps_pdf = _build_pdf_bytes([[
        "Phase II Study in Triple-Negative Breast Cancer (TNBC)",
        "Inclusion Criteria:",
        "1. Age >= 18 years, Stage IV TNBC.",
        "2. PD-L1 CPS >= 10 by IHC 22C3 assay.",
    ]])
    cps_parsed = ProtocolPDFParser().parse(cps_pdf, "tnbc_cps.pdf")
    assert "min_pdl1_tps" not in cps_parsed.eligibility.structured_filters
    cps_crit = next(c for c in cps_parsed.eligibility.criteria if c.criterion_id == "CRIT-PDL1-CPS")
    assert cps_crit.threshold == 10.0
    assert cps_crit.unit == "CPS"
    assert cps_crit.review_status == "NEEDS_REVIEW"

    # C-3b: Explicit TPS maps to min_pdl1_tps with provenance
    tps_pdf = _build_pdf_bytes([[
        "Phase III Study in Metastatic NSCLC",
        "Inclusion Criteria:",
        "1. Age >= 18 years, Stage IV NSCLC.",
        "2. PD-L1 TPS >= 50%.",
    ]])
    tps_parsed = ProtocolPDFParser().parse(tps_pdf, "nsclc_tps.pdf")
    assert tps_parsed.eligibility.structured_filters["min_pdl1_tps"] == 50.0
    tps_crit = next(c for c in tps_parsed.eligibility.criteria if c.criterion_id == "CRIT-PDL1")
    assert tps_crit.unit == "%"
    assert tps_crit.source_page == 1

    # C-3c: Unspecified PD-L1 >= 20% must NOT assume TPS
    unspec_pdf = _build_pdf_bytes([[
        "Phase III Study in Metastatic NSCLC",
        "Inclusion Criteria:",
        "1. Age >= 18 years, Stage IV NSCLC.",
        "2. Tumor PD-L1 >= 20%.",
    ]])
    unspec_parsed = ProtocolPDFParser().parse(unspec_pdf, "nsclc_pdl1_unspec.pdf")
    assert "min_pdl1_tps" not in unspec_parsed.eligibility.structured_filters
    u_crit = next(c for c in unspec_parsed.eligibility.criteria if c.criterion_id == "CRIT-PDL1")
    assert u_crit.review_status == "NEEDS_REVIEW"
    assert u_crit.validation_status == "AMBIGUOUS"


def test_lab_provenance_and_conflicts_preserved_in_structured_criteria():
    # C-4: Conflicting ANC thresholds must emit CONFLICT/AMBIGUOUS and drop min_anc
    pdf = _build_pdf_bytes([[
        "Phase III NSCLC Study",
        "Inclusion Criteria:",
        "1. Age >= 18 years, Stage IV NSCLC, ECOG <= 1.",
        "2. ANC >= 1500/uL, Platelets >= 100,000/uL, Hemoglobin >= 9.0 g/dL, ALT <= 2.5 x ULN.",
        "3. Alternate arm requires ANC >= 1000/uL.",
    ]])
    parsed = ProtocolPDFParser().parse(pdf, "lab_conflicts.pdf")
    by_id = {c.criterion_id: c for c in parsed.eligibility.criteria}
    assert "min_anc" not in parsed.eligibility.structured_filters
    assert by_id["CRIT-ANC"].criterion_type == "CONFLICT"
    assert by_id["CRIT-ANC"].review_status == "AMBIGUOUS"
    assert by_id["CRIT-ANC"].conflict_details
    for cid in ("CRIT-PLT", "CRIT-HGB", "CRIT-ALT", "CRIT-CANCER"):
        assert cid in by_id
        assert by_id[cid].source_type == "PDF_EXTRACTED"
        assert by_id[cid].source_page == 1
        assert by_id[cid].source_text


def test_gemini_max_age_routes_through_provenance_and_respects_age_conflict(monkeypatch):
    # C-5a: Gemini-extracted max_age gets AI_EXTRACTED / NEEDS_REVIEW provenance
    pdf = _build_pdf_bytes([[
        "Phase II Open-Label Oncology Trial With Narrative Schedule",
        "This study enrolls adults aged 18 or older with solid tumors for a multi-cycle outpatient treatment plan.",
        "Participants attend clinic every three weeks for vitals, safety laboratories, and disease restaging scans.",
    ]])
    monkeypatch.setattr(
        ProtocolPDFParser,
        "_try_gemini_semantic_extract",
        lambda self, full_text, filename: {
            "_used_model": "gemini-test",
            "title": "Narrative Oncology Study",
            "phase": "Phase II",
            "indication": "NSCLC",
            "inclusion_criteria": ["Age >= 18 and <= 75 years"],
            "exclusion_criteria": [],
            "min_age": 18,
            "max_age": 75,
            "min_egfr": 50.0,
            "max_ecog": 1,
            "allow_stable_brain_mets": True,
            "visits": [],
        },
    )
    parsed = ProtocolPDFParser().parse(pdf, "gemini_max_age.pdf")
    assert parsed.eligibility.structured_filters["max_age"] == 75
    by_id = {c.criterion_id: c for c in parsed.eligibility.criteria}
    assert "CRIT-MAX-AGE" in by_id
    assert by_id["CRIT-MAX-AGE"].source_type == "AI_EXTRACTED"
    assert by_id["CRIT-MAX-AGE"].validation_status == "AI_EXTRACTED"
    assert by_id["CRIT-MAX-AGE"].review_status == "NEEDS_REVIEW"

    # C-5b: Ambiguous regex age conflict blocks Gemini max_age override
    conflict_pdf = _build_pdf_bytes([[
        "Phase II NSCLC Study With Age Conflict",
        "Inclusion Criteria:",
        "1. Age >= 18 years and age >= 21 years.",
        "Additional prose describing clinic schedules across twelve weeks for participants receiving standard therapy.",
    ]])
    parsed_conflict = ProtocolPDFParser().parse(conflict_pdf, "gemini_age_conflict.pdf")
    assert "max_age" not in parsed_conflict.eligibility.structured_filters
    assert "min_age" not in parsed_conflict.eligibility.structured_filters
    assert parsed_conflict.eligibility.has_conflicting_criteria is True
