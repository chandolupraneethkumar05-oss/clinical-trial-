"""
ProtocolShield Protocol Management & Burden Analysis API Routes
"""
import html
import io
import json
import logging
import re
import textwrap
from datetime import datetime, timezone
from typing import Any, Optional
from fastapi import APIRouter, HTTPException, UploadFile, File, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from app.models.protocol import ClinicalTrialProtocol, ProtocolEligibilityCriteria
from app.models.burden import ProtocolVisit, AssessmentProcedure, PatientBurdenBreakdown
from app.engine.burden_scorer import burden_engine, STANDARD_PROCEDURE_CATALOG
from app.engine.pdf_parser import ProtocolPDFParser
from app.core.security import require_role, AuthenticatedUser
from app.db.duckdb_client import db_client

router = APIRouter(prefix="/protocol", tags=["Protocol Analysis"])
logger = logging.getLogger(__name__)


# ── Canonical Sample Protocol Factories ──────────────────────────────────────

def get_canonical_nsclc_sample_protocol() -> ClinicalTrialProtocol:
    """
    Constructs a realistic Phase III Oncology Clinical Trial Protocol:
    'A Randomized, Double-Blind Phase 3 Study of Novel Anti-PD-1 Antibody + Chemotherapy
    vs Placebo + Chemotherapy in Treatment-Naïve Metastatic Non-Small Cell Lung Cancer'
    Duration: 52 Weeks, 14 Visits, Multiple CT Scans, Serial PKs, Safety Monitoring.
    """
    p_vitals   = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["vitals"])
    p_ecg      = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["ecg"])
    p_labs     = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["safety_labs"])
    p_pk       = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["pk_serial"])
    p_infusion = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["iv_infusion"])
    p_ct       = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["ct_scan"])
    p_mri      = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["brain_mri"])
    p_biopsy   = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["tumor_biopsy"])
    p_pro      = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["pro_survey"])

    visits = [
        ProtocolVisit(visit_id="V-01", week_number=-2,
                      visit_name="Screening & Baseline Workup",
                      procedures=[p_vitals, p_ecg, p_labs, p_ct, p_mri, p_biopsy, p_pro]),
        ProtocolVisit(visit_id="V-02", week_number=0,
                      visit_name="Cycle 1 Day 1 (C1D1 - Baseline Infusion & Dense PK)",
                      procedures=[p_vitals, p_labs, p_infusion, p_pk, p_ecg]),
        ProtocolVisit(visit_id="V-03", week_number=3,
                      visit_name="Cycle 2 Day 1 (C2D1 - Maintenance)",
                      procedures=[p_vitals, p_labs, p_infusion]),
        ProtocolVisit(visit_id="V-04", week_number=6,
                      visit_name="Cycle 3 Day 1 (C3D1 - Restaging CT & PK)",
                      procedures=[p_vitals, p_labs, p_infusion, p_ct, p_pk, p_pro]),
        ProtocolVisit(visit_id="V-05", week_number=9,
                      visit_name="Cycle 4 Day 1 (C4D1 - Maintenance)",
                      procedures=[p_vitals, p_labs, p_infusion]),
        ProtocolVisit(visit_id="V-06", week_number=12,
                      visit_name="Cycle 5 Day 1 (C5D1 - RECIST Restaging & Repeat Biopsy)",
                      procedures=[p_vitals, p_labs, p_infusion, p_ct, p_biopsy, p_pro]),
        ProtocolVisit(visit_id="V-07", week_number=15,
                      visit_name="Cycle 6 Day 1 (C6D1)",
                      procedures=[p_vitals, p_labs, p_infusion]),
        ProtocolVisit(visit_id="V-08", week_number=18,
                      visit_name="Cycle 7 Day 1 (C7D1 - Restaging CT)",
                      procedures=[p_vitals, p_labs, p_infusion, p_ct, p_pro]),
        ProtocolVisit(visit_id="V-09", week_number=24,
                      visit_name="Cycle 9 Day 1 (C9D1 - Restaging CT)",
                      procedures=[p_vitals, p_labs, p_infusion, p_ct, p_pro]),
        ProtocolVisit(visit_id="V-10", week_number=30,
                      visit_name="Cycle 11 Day 1 (C11D1)",
                      procedures=[p_vitals, p_labs, p_infusion]),
        ProtocolVisit(visit_id="V-11", week_number=36,
                      visit_name="Cycle 13 Day 1 (C13D1 - Restaging CT)",
                      procedures=[p_vitals, p_labs, p_infusion, p_ct, p_pro]),
        ProtocolVisit(visit_id="V-12", week_number=42,
                      visit_name="Cycle 15 Day 1 (C15D1)",
                      procedures=[p_vitals, p_labs, p_infusion]),
        ProtocolVisit(visit_id="V-13", week_number=48,
                      visit_name="Cycle 17 Day 1 (C17D1 - Restaging CT)",
                      procedures=[p_vitals, p_labs, p_infusion, p_ct, p_pro]),
        ProtocolVisit(visit_id="V-14", week_number=52,
                      visit_name="Week 52 End of Treatment (EOT) Evaluation",
                      procedures=[p_vitals, p_labs, p_ct, p_mri, p_ecg, p_pro]),
    ]

    eligibility = ProtocolEligibilityCriteria(
        inclusion_criteria=[
            "Histologically or cytologically confirmed metastatic Non-Small Cell Lung Cancer (Stage IV)",
            "Age >= 18 and <= 75 years at time of signing informed consent",
            "ECOG performance status 0 or 1",
            "Adequate bone marrow reserve: ANC >= 1,500/uL, Platelets >= 100,000/uL, Hemoglobin >= 9.0 g/dL",
            "Adequate renal function: Serum creatinine <= 1.5 x ULN or eGFR >= 60 mL/min/1.73m2",
            "Adequate hepatic function: Total bilirubin <= 1.5 x ULN, AST/ALT <= 2.5 x ULN",
            "Measurable disease per RECIST v1.1 criteria",
            "Agreement to provide mandatory baseline archival or fresh core needle tumor biopsy",
        ],
        exclusion_criteria=[
            "Documented EGFR sensitizing mutation or ALK gene rearrangement",
            "Untreated or symptomatic Central Nervous System (CNS) metastases or leptomeningeal disease",
            "Active autoimmune disease requiring systemic immunosuppressive therapy within 2 years",
            "Prior systemic therapy for metastatic disease",
            "Clinically significant cardiovascular disease: NYHA Class >= II congestive heart failure",
        ],
        structured_filters={
            "min_age": 18,
            "max_age": 75,
            "target_cancer_types": ["NSCLC"],
            "allowed_stages": ["Stage IV (Oligometastatic)", "Stage IV (Polymetastatic)"],
            "max_ecog": 1,
            "min_anc": 1500.0,
            "min_platelets": 100.0,
            "min_hemoglobin": 9.0,
            "min_egfr": 60.0,
            "max_total_bilirubin": 1.5,
            "max_alt_multiplier": 2.5,
            "min_prior_lines": 0,
            "max_prior_lines": 0,
            "exclude_active_brain_mets": True,
            "allow_stable_brain_mets": True,
            "exclude_active_autoimmune": True,
            "target_biomarker_egfr_negative": True,
        },
    )

    burden = burden_engine.calculate_protocol_burden(visits, study_duration_weeks=52)

    return ClinicalTrialProtocol(
        protocol_id="PS-ONC-2026-001",
        nct_id="NCT03845296",
        title="A Phase 3, Multicenter Study of Anti-PD-1 Monoclonal Antibody in First-Line Metastatic Non-Small Cell Lung Cancer",
        phase="Phase III",
        indication="Metastatic Non-Small Cell Lung Cancer (NSCLC)",
        study_duration_weeks=52,
        target_enrollment=450,
        visits=visits,
        eligibility=eligibility,
        burden=burden,
        source_filename="MK3475_042_Keynote_Study_Protocol.pdf",
        extracted_page_count=148,
    )


def get_canonical_tnbc_sample_protocol() -> ClinicalTrialProtocol:
    """
    Triple-Negative Breast Cancer (TNBC) Phase II ADC + IO Combination:
    'A Phase 2, Open-Label Study of Sacituzumab Govitecan + Pembrolizumab in
    Previously Untreated Metastatic Triple-Negative Breast Cancer'
    Duration: 42 Weeks, 10 Visits, Dense PK on C1D1/C2D1, PRO surveys.
    """
    p_vitals   = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["vitals"])
    p_ecg      = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["ecg"])
    p_labs     = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["safety_labs"])
    p_pk       = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["pk_serial"])
    p_infusion = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["iv_infusion"])
    p_ct       = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["ct_scan"])
    p_biopsy   = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["tumor_biopsy"])
    p_pro      = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["pro_survey"])

    visits = [
        ProtocolVisit(visit_id="V-01", week_number=-2,
                      visit_name="Screening — Baseline Workup & Mandatory Biopsy",
                      procedures=[p_vitals, p_ecg, p_labs, p_ct, p_biopsy, p_pro]),
        ProtocolVisit(visit_id="V-02", week_number=0,
                      visit_name="C1D1 — ADC Infusion & Dense PK Sampling",
                      procedures=[p_vitals, p_labs, p_infusion, p_pk, p_ecg]),
        ProtocolVisit(visit_id="V-03", week_number=1,
                      visit_name="C1D8 — ADC Second Dose",
                      procedures=[p_vitals, p_labs, p_infusion]),
        ProtocolVisit(visit_id="V-04", week_number=3,
                      visit_name="C2D1 — IO + ADC Combo & PK Sparse",
                      procedures=[p_vitals, p_labs, p_infusion, p_pk]),
        ProtocolVisit(visit_id="V-05", week_number=4,
                      visit_name="C2D8 — ADC Maintenance",
                      procedures=[p_vitals, p_labs, p_infusion]),
        ProtocolVisit(visit_id="V-06", week_number=6,
                      visit_name="C3D1 — Restaging CT & PRO Assessment",
                      procedures=[p_vitals, p_labs, p_infusion, p_ct, p_pro]),
        ProtocolVisit(visit_id="V-07", week_number=12,
                      visit_name="C5D1 — Mid-Study CT & Repeat Core Biopsy",
                      procedures=[p_vitals, p_labs, p_infusion, p_ct, p_biopsy, p_pro]),
        ProtocolVisit(visit_id="V-08", week_number=18,
                      visit_name="C7D1 — Restaging CT",
                      procedures=[p_vitals, p_labs, p_infusion, p_ct, p_pro]),
        ProtocolVisit(visit_id="V-09", week_number=30,
                      visit_name="C11D1 — Restaging CT",
                      procedures=[p_vitals, p_labs, p_infusion, p_ct, p_pro]),
        ProtocolVisit(visit_id="V-10", week_number=42,
                      visit_name="End of Treatment (EOT) — Final Safety & Imaging",
                      procedures=[p_vitals, p_labs, p_ct, p_ecg, p_pro]),
    ]

    eligibility = ProtocolEligibilityCriteria(
        inclusion_criteria=[
            "Histologically confirmed metastatic Triple-Negative Breast Cancer (ER-, PR-, HER2-)",
            "Age >= 18 years at time of informed consent",
            "ECOG performance status 0 or 1",
            "No prior systemic chemotherapy for metastatic disease (prior neoadjuvant allowed if >12 months)",
            "Adequate renal function: eGFR >= 50 mL/min/1.73m2",
            "Adequate bone marrow: ANC >= 1,500/uL, Platelets >= 100,000/uL, Hemoglobin >= 9.0 g/dL",
            "Measurable disease per RECIST v1.1",
            "PD-L1 combined positive score (CPS) >= 10 by IHC 22C3 assay (IO cohort arm)",
        ],
        exclusion_criteria=[
            "Known HER2-positive or hormone receptor-positive (ER+/PR+) breast cancer",
            "Prior anthracycline cumulative dose > 360 mg/m2 (doxorubicin equivalent)",
            "Active inflammatory bowel disease or history of Grade >=3 immune-related colitis",
            "Symptomatic CNS metastases requiring urgent treatment",
            "Active autoimmune disease or concurrent immunosuppressive therapy",
            "Known UGT1A1*28 homozygous genotype (SN-38 metabolism risk)",
        ],
        structured_filters={
            "min_age": 18,
            "target_cancer_types": ["Breast Cancer", "TNBC", "Triple Negative", "Triple-Negative"],
            "allowed_stages": ["Stage IV (Oligometastatic)", "Stage IV (Polymetastatic)"],
            "max_ecog": 1,
            "min_egfr": 50.0,
            "min_anc": 1500.0,
            "min_platelets": 100.0,
            "min_hemoglobin": 9.0,
            "min_prior_lines": 0,
            "max_prior_lines": 0,
            "exclude_active_brain_mets": True,
            "allow_stable_brain_mets": True,
            "exclude_active_autoimmune": True,
            "target_biomarker_her2_negative": True,
            "target_biomarker_hormone_receptor_negative": True,
        },
    )

    burden = burden_engine.calculate_protocol_burden(visits, study_duration_weeks=42)

    return ClinicalTrialProtocol(
        protocol_id="PS-ONC-2026-002",
        nct_id="NCT04468321",
        title="Phase 2, Open-Label Study of Sacituzumab Govitecan + Pembrolizumab in Metastatic Triple-Negative Breast Cancer",
        phase="Phase II",
        indication="Metastatic Triple-Negative Breast Cancer (TNBC)",
        study_duration_weeks=42,
        target_enrollment=120,
        visits=visits,
        eligibility=eligibility,
        burden=burden,
        source_filename="ASCENT_IO_Phase2_Protocol_v3.pdf",
        extracted_page_count=112,
    )


def get_canonical_myeloma_sample_protocol() -> ClinicalTrialProtocol:
    """
    Multiple Myeloma Phase III BCMA-directed Bispecific Antibody:
    'A Phase 3, Randomized Study of Teclistamab vs Standard-of-Care in
    Relapsed/Refractory Multiple Myeloma (3+ Prior Lines)'
    Duration: 60 Weeks, 12 Visits. Includes step-up dosing, inpatient monitoring, bone marrow biopsy.
    """
    p_vitals   = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["vitals"])
    p_ecg      = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["ecg"])
    p_labs     = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["safety_labs"])
    p_pk       = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["pk_serial"])
    p_infusion = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["iv_infusion"])
    p_ct       = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["ct_scan"])
    p_bm       = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["bone_marrow_biopsy"])
    p_pro      = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG["pro_survey"])

    visits = [
        ProtocolVisit(visit_id="V-01", week_number=-2,
                      visit_name="Screening — Baseline Myeloma Workup",
                      procedures=[p_vitals, p_ecg, p_labs, p_ct, p_bm, p_pro]),
        # Step-up dosing schedule (inpatient monitoring required)
        ProtocolVisit(visit_id="V-02", week_number=0,
                      visit_name="Step-Up Dose 1 (SUD1) — Inpatient 24h Monitoring",
                      procedures=[p_vitals, p_labs, p_infusion, p_pk, p_ecg]),
        ProtocolVisit(visit_id="V-03", week_number=0,
                      visit_name="Step-Up Dose 2 (SUD2) — Inpatient 24h Monitoring",
                      procedures=[p_vitals, p_labs, p_infusion, p_pk]),
        ProtocolVisit(visit_id="V-04", week_number=1,
                      visit_name="C1D1 — Full Therapeutic Dose Initiation",
                      procedures=[p_vitals, p_labs, p_infusion, p_pk, p_ecg]),
        ProtocolVisit(visit_id="V-05", week_number=2,
                      visit_name="C1D8 — Weekly Dosing",
                      procedures=[p_vitals, p_labs, p_infusion]),
        ProtocolVisit(visit_id="V-06", week_number=3,
                      visit_name="C1D15 — Weekly Dosing",
                      procedures=[p_vitals, p_labs, p_infusion]),
        ProtocolVisit(visit_id="V-07", week_number=4,
                      visit_name="C2D1 — Bi-weekly Dosing & Response Assessment",
                      procedures=[p_vitals, p_labs, p_infusion, p_bm, p_pro]),
        ProtocolVisit(visit_id="V-08", week_number=8,
                      visit_name="C3D1 — MRI/CT Restaging",
                      procedures=[p_vitals, p_labs, p_infusion, p_ct, p_pro]),
        ProtocolVisit(visit_id="V-09", week_number=12,
                      visit_name="C4D1 — Bone Marrow Biopsy & Minimal Residual Disease",
                      procedures=[p_vitals, p_labs, p_infusion, p_bm, p_pro]),
        ProtocolVisit(visit_id="V-10", week_number=24,
                      visit_name="C7D1 — Mid-Study Comprehensive Evaluation",
                      procedures=[p_vitals, p_labs, p_infusion, p_ct, p_bm, p_pro]),
        ProtocolVisit(visit_id="V-11", week_number=48,
                      visit_name="C13D1 — Annual Restaging",
                      procedures=[p_vitals, p_labs, p_infusion, p_ct, p_pro]),
        ProtocolVisit(visit_id="V-12", week_number=60,
                      visit_name="End of Treatment (EOT) — Final Response Assessment",
                      procedures=[p_vitals, p_labs, p_ct, p_bm, p_ecg, p_pro]),
    ]

    eligibility = ProtocolEligibilityCriteria(
        inclusion_criteria=[
            "Confirmed diagnosis of Multiple Myeloma per IMWG 2016 criteria",
            "Received >= 3 prior lines of therapy including a proteasome inhibitor, IMiD, and anti-CD38 antibody",
            "Age >= 18 years at time of informed consent",
            "ECOG performance status 0, 1, or 2",
            "Adequate renal function: eGFR >= 40 mL/min/1.73m2 (CKD stage 1-3b eligible)",
            "Measurable disease: serum M-protein >= 0.5 g/dL or urine M-protein >= 200 mg/24h",
            "BCMA expression confirmed by IHC or flow cytometry on bone marrow biopsy",
        ],
        exclusion_criteria=[
            "Prior BCMA-targeted therapy (CAR-T or bispecific antibody) within 6 months",
            "Active plasma cell leukemia (> 20% circulating plasma cells)",
            "Uncontrolled or active CNS myeloma involvement",
            "Clinically significant Cytokine Release Syndrome (CRS) history Grade >= 3",
            "Active infections requiring systemic antimicrobial therapy",
        ],
        structured_filters={
            "min_age": 18,
            "target_cancer_types": ["Multiple Myeloma"],
            "allowed_stages": [
                "Stage I (ISS)", "Stage II (ISS)", "Stage III (ISS)",
                "Stage IV (Oligometastatic)", "Stage IV (Polymetastatic)"
            ],
            "max_ecog": 2,
            "min_egfr": 40.0,
            "max_prior_lines": 10,
            "min_prior_lines": 3,
            "exclude_active_brain_mets": True,
            "allow_stable_brain_mets": True,
            "exclude_active_autoimmune": False,
            "target_biomarker_bcma_positive": True,
        },
    )

    burden = burden_engine.calculate_protocol_burden(visits, study_duration_weeks=60)

    return ClinicalTrialProtocol(
        protocol_id="PS-ONC-2026-003",
        nct_id="NCT05231707",
        title="Phase 3, Randomized Study of Teclistamab (BCMA Bispecific) vs Standard-of-Care in Relapsed/Refractory Multiple Myeloma",
        phase="Phase III",
        indication="Relapsed/Refractory Multiple Myeloma (BCMA-directed)",
        study_duration_weeks=60,
        target_enrollment=300,
        visits=visits,
        eligibility=eligibility,
        burden=burden,
        source_filename="MAJESTATIK_Phase3_Protocol_v2.pdf",
        extracted_page_count=187,
    )


# ── Route Handlers ────────────────────────────────────────────────────────────

SAMPLE_PROTOCOL_MAP = {
    "nsclc": get_canonical_nsclc_sample_protocol,
    "tnbc": get_canonical_tnbc_sample_protocol,
    "myeloma": get_canonical_myeloma_sample_protocol,
}

_TEMPLATE_UI_METADATA = {
    "nsclc": {
        "label": "Phase III · NSCLC",
        "short_name": "Anti-PD-1 + Chemotherapy",
        "highlights": ["Serial PK", "RECIST"],
    },
    "tnbc": {
        "label": "Phase II · TNBC",
        "short_name": "ADC + IO Combination",
        "highlights": ["Dense PK", "PRO"],
    },
    "myeloma": {
        "label": "Phase III · Myeloma",
        "short_name": "BCMA Bispecific Antibody",
        "highlights": ["Step-Up Dosing", "BM Biopsy"],
    },
}

MAX_PDF_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB limit


def get_protocol_template_summaries() -> list[dict[str, Any]]:
    """Returns canonical summary metadata for every built-in protocol template."""
    summaries: list[dict[str, Any]] = []
    for template_type, factory in SAMPLE_PROTOCOL_MAP.items():
        proto = factory()
        ui_meta = _TEMPLATE_UI_METADATA.get(template_type, {})
        visit_count = len(proto.visits)
        summaries.append(
            {
                "type": template_type,
                "protocol_id": proto.protocol_id,
                "title": proto.title,
                "phase": proto.phase,
                "indication": proto.indication,
                "label": ui_meta.get("label", f"{proto.phase} · {template_type.upper()}"),
                "short_name": ui_meta.get("short_name", proto.title),
                "visit_count": visit_count,
                "study_duration_weeks": proto.study_duration_weeks,
                "extracted_page_count": proto.extracted_page_count,
                "composite_pbi_score": proto.burden.composite_pbi_score if proto.burden else None,
                "highlights": [
                    f"{visit_count} Visits",
                    f"{proto.study_duration_weeks} Weeks",
                    *ui_meta.get("highlights", []),
                ],
            }
        )
    return summaries


@router.get("/templates")
async def list_protocol_templates():
    """Returns metadata and upload constraints for built-in protocol templates."""
    return {
        "source": "backend",
        "max_pdf_upload_mb": MAX_PDF_UPLOAD_BYTES // (1024 * 1024),
        "templates": get_protocol_template_summaries(),
    }


@router.get("/sample", response_model=ClinicalTrialProtocol)
async def get_sample_protocol():
    """Returns a fully populated, clinically realistic Phase III oncology protocol (NSCLC default)."""
    return get_canonical_nsclc_sample_protocol()


@router.get("/sample/{protocol_type}", response_model=ClinicalTrialProtocol)
async def get_sample_protocol_by_type(protocol_type: str):
    """
    Returns one of three built-in clinically calibrated protocol templates.
    protocol_type: 'nsclc' | 'tnbc' | 'myeloma'
    """
    factory = SAMPLE_PROTOCOL_MAP.get(protocol_type.lower())
    if not factory:
        raise HTTPException(
            status_code=404,
            detail=f"Protocol type '{protocol_type}' not found. Valid types: nsclc, tnbc, myeloma"
        )
    return factory()


@router.post("/upload", response_model=ClinicalTrialProtocol)
async def upload_protocol_pdf(
    file: UploadFile = File(...),
    _user: AuthenticatedUser = Depends(require_role(["doctor", "admin"]))
):
    """
    Accepts a clinical trial protocol PDF and extracts:
    - Schedule of Assessments (SoA) with procedure mapping
    - Inclusion/Exclusion eligibility criteria
    - eGFR, ECOG, age thresholds from eligibility text
    - Composite Patient Burden Index (Tufts CSDD scoring)

    Falls back gracefully to enriched canonical defaults when PDF extraction yields sparse data.
    Requires doctor or administrator role.
    """
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=400,
            detail="Only PDF files are accepted. Please upload a .pdf file."
        )

    try:
        file_bytes = await file.read(MAX_PDF_UPLOAD_BYTES + 1)
        if len(file_bytes) > MAX_PDF_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Uploaded PDF exceeds the maximum allowed size of 25 MB."
            )
        if len(file_bytes) == 0:
            raise HTTPException(status_code=400, detail="Uploaded PDF file is empty (0 bytes).")
        if len(file_bytes) < 64:
            raise HTTPException(status_code=400, detail="Uploaded file appears to be too small or corrupt.")
        if not file_bytes.lstrip().startswith(b"%PDF"):
            raise HTTPException(
                status_code=400,
                detail="Uploaded file is not a valid PDF document (missing %PDF header)."
            )

        # Validate PDF integrity & detect password protection before ingestion
        try:
            import pymupdf as fitz
        except ImportError:
            try:
                import fitz  # type: ignore
            except ImportError:
                fitz = None

        if fitz is not None:
            pdf_check_doc = None
            try:
                pdf_check_doc = fitz.open(stream=file_bytes, filetype="pdf")
                if getattr(pdf_check_doc, "needs_pass", False):
                    raise HTTPException(
                        status_code=422,
                        detail="Uploaded PDF is password-protected or encrypted. Please upload an unlocked PDF."
                    )
                if len(pdf_check_doc) == 0:
                    raise HTTPException(
                        status_code=422,
                        detail="Uploaded PDF contains zero readable pages."
                    )
            except HTTPException:
                raise
            except Exception:
                raise HTTPException(
                    status_code=422,
                    detail="Uploaded PDF file is corrupt or unreadable and could not be opened."
                )
            finally:
                if pdf_check_doc is not None:
                    try:
                        pdf_check_doc.close()
                    except Exception:
                        pass

        parser = ProtocolPDFParser()
        protocol = parser.parse(file_bytes, file.filename)

        # Atomically persist extracted protocol to DuckDB uploaded_protocols table
        with db_client.transaction() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO uploaded_protocols (protocol_id, data_json, uploaded_by, uploaded_at)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (protocol.protocol_id, protocol.model_dump_json(), _user.email)
            )

        try:
            from app.api.routes_audit import record_audit_event
            record_audit_event(
                user_id=_user.id,
                user_name=_user.name,
                user_role=_user.role,
                action="PROTOCOL_PDF_UPLOAD",
                resource_type="PROTOCOL",
                resource_id=protocol.protocol_id,
                details=f"Uploaded and extracted clinical trial protocol '{protocol.title}' ({protocol.protocol_id}) from PDF file {file.filename}."
            )
        except Exception:
            logger.exception("Failed to record audit event for protocol upload")

        return protocol

    except HTTPException:
        raise
    except Exception:
        logger.exception("Protocol PDF extraction failed for file: %s", file.filename)
        raise HTTPException(
            status_code=500,
            detail="Protocol extraction failed. Please ensure the file is a valid clinical trial protocol PDF."
        )


@router.get("/uploaded", response_model=list[ClinicalTrialProtocol])
async def get_uploaded_protocols(_user: AuthenticatedUser = Depends(require_role(["doctor", "admin"]))):
    """Retrieves all stored uploaded protocols from DuckDB."""
    conn = db_client.get_connection()
    try:
        rows = conn.execute("SELECT data_json FROM uploaded_protocols ORDER BY uploaded_at DESC").fetchall()
        protocols = []
        for r in rows:
            try:
                protocols.append(ClinicalTrialProtocol(**json.loads(r[0])))
            except Exception:
                continue
        return protocols
    finally:
        conn.close()


@router.post("/score-burden", response_model=PatientBurdenBreakdown)
async def score_protocol_burden(
    visits: list[ProtocolVisit],
    duration_weeks: int = Query(default=52, ge=4, le=156),
    _user: AuthenticatedUser = Depends(require_role(["doctor", "admin"]))
):
    """Calculates composite Patient Burden Index and friction analytics for submitted visits. Requires doctor or admin role."""
    try:
        return burden_engine.calculate_protocol_burden(visits, study_duration_weeks=duration_weeks)
    except Exception:
        logger.exception("Protocol burden scoring failed")
        raise HTTPException(status_code=500, detail="An unexpected error occurred calculating protocol burden.")


@router.get("/procedures-catalog")
async def get_procedures_catalog():
    """Returns canonical catalog of standard clinical trial procedures with weights."""
    return list(STANDARD_PROCEDURE_CATALOG.values())


class ProtocolDossierExportRequest(BaseModel):
    protocol: ClinicalTrialProtocol
    funnel_data: Optional[dict[str, Any]] = None
    total_cohort_size: int = Field(default=10000, ge=0)
    applied_amendment_ids: list[str] = Field(default_factory=list)


_PDF_TEXT_REPLACEMENTS = (
    ("\u2014", "--"),     # em dash
    ("\u2013", "-"),      # en dash
    ("\u2265", ">="),     # >=
    ("\u2264", "<="),     # <=
    ("\u2192", "->"),     # right arrow
    ("\u2022", "*"),      # bullet
    ("\u00b5", "u"),      # micro sign
    ("\u03bc", "u"),      # Greek lowercase mu
    ("\u00b2", "2"),      # superscript 2
    ("\u00b3", "3"),      # superscript 3
    ("\u2079", "9"),      # superscript 9
    ("\u2080", "0"),      # subscript 0
    ("\u2081", "1"),      # subscript 1
    ("\u2082", "2"),      # subscript 2
    ("\u2083", "3"),      # subscript 3
    ("\u00b1", "+/-"),    # plus-minus
    ("\u00b0", " deg "),  # degree sign
    ("\u03b1", "alpha"),  # Greek alpha
    ("\u03b2", "beta"),   # Greek beta
    ("\u03b3", "gamma"),  # Greek gamma
    ("\u0394", "Delta"),  # Greek capital Delta
    ("\u2018", "'"),
    ("\u2019", "'"),
    ("\u201c", '"'),
    ("\u201d", '"'),
    ("\u00a0", " "),
)


def _normalize_unicode_pdf_text(value: Any) -> str:
    """
    Preserves clinical Unicode characters (Greek letters, μ, ≤, ≥, ±, °, subscripts/superscripts)
    for PyMuPDF Story rendering, while replacing control/astral emoji characters cleanly with '?'.
    """
    raw = str(value if value is not None else "").replace("\u00a0", " ")
    out: list[str] = []
    for ch in raw:
        code = ord(ch)
        if ch in ("\n", "\r", "\t") or (0x20 <= code <= 0xFFFF):
            out.append(ch)
        else:
            out.append("?")
    return "".join(out)


def _pdf_safe_text(value: Any) -> str:
    """Explicitly documented lossy fallback for built-in Type1 Helvetica when Story HTML layout is unavailable."""
    cleaned = str(value if value is not None else "")
    for src, dst in _PDF_TEXT_REPLACEMENTS:
        cleaned = cleaned.replace(src, dst)
    return cleaned.encode("latin-1", errors="replace").decode("latin-1")


def _render_helvetica_fallback_pdf(
    fitz: Any,
    proto: ClinicalTrialProtocol,
    burden: PatientBurdenBreakdown,
    funnel: dict[str, Any],
    user: AuthenticatedUser,
    generated_utc: str,
    applied_amendment_ids: list[str],
    total_cohort_size: int,
) -> bytes:
    """Renders PDF dossier using Type1 Helvetica when Story API is unavailable."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    y = 48.0

    def _next_page_if_needed(needed: float = 28.0) -> None:
        nonlocal page, y
        if y + needed > 790.0:
            page = doc.new_page(width=595, height=842)
            y = 48.0

    def _draw_heading(title: str) -> None:
        nonlocal y
        _next_page_if_needed(34.0)
        y += 8.0
        page.insert_text((44, y), _pdf_safe_text(title), fontsize=12, fontname="helv", color=(0.12, 0.14, 0.17))
        y += 6.0
        page.draw_line((44, y), (551, y), color=(0.82, 0.8, 0.76), width=0.8)
        y += 14.0

    def _draw_lines(text: str, fontsize: float = 9.5, indent: float = 48.0, color=(0.2, 0.22, 0.25)) -> None:
        nonlocal y
        for raw_line in _pdf_safe_text(text).splitlines() or [""]:
            wrapped = textwrap.wrap(raw_line, width=88) or [""]
            for seg in wrapped:
                _next_page_if_needed(16.0)
                page.insert_text((indent, y), seg, fontsize=fontsize, fontname="helv", color=color)
                y += 13.5

    page.draw_rect(fitz.Rect(0, 0, 595, 86), color=None, fill=(0.11, 0.12, 0.13))
    page.insert_text((44, 34), "PROTOCOLSHIELD FEASIBILITY & ATTRITION DOSSIER", fontsize=13, fontname="helv", color=(1, 1, 1))
    page.insert_text(
        (44, 54),
        _pdf_safe_text(f"Study ID: {proto.protocol_id}   |   Phase: {proto.phase}   |   Duration: {proto.study_duration_weeks} Weeks"),
        fontsize=9.5,
        fontname="helv",
        color=(0.85, 0.84, 0.82),
    )
    page.insert_text(
        (44, 70),
        _pdf_safe_text(f"Prepared for: {user.name} ({user.role.upper()})   |   Generated UTC: {generated_utc}"),
        fontsize=8.5,
        fontname="helv",
        color=(0.72, 0.72, 0.72),
    )
    y = 108.0

    _draw_heading("1. Protocol Overview")
    _draw_lines(f"Title: {proto.title}", fontsize=10)
    _draw_lines(f"Indication: {proto.indication}   |   NCT ID: {proto.nct_id or 'Not Assigned'}")
    _draw_lines(f"Target Enrollment: {proto.target_enrollment}   |   Extraction Status: {proto.extraction_status or 'extracted'}")

    _draw_heading("2. Tufts CSDD Patient Burden Index (PBI)")
    _draw_lines(
        f"Composite PBI Score: {burden.composite_pbi_score} / 100 ({burden.attrition_risk_tier} Friction)\n"
        f"Subscores -> Temporal: {burden.temporal_burden_score} | Invasive: {burden.invasive_burden_score} | Cognitive: {burden.cognitive_burden_score}\n"
        f"Scheduled Visits: {burden.total_study_visits} | Clinic Dwell: {burden.total_clinic_hours} hrs | "
        f"Blood Draws: {burden.total_blood_draws} | Scans: {burden.total_imaging_scans} | Biopsies: {burden.total_biopsies}\n"
        f"Peak Burden Weeks: {', '.join(f'Wk {w}' for w in (burden.peak_burden_weeks or [])) or 'None identified'}"
    )
    _draw_lines(f"Clinical Rationale: {burden.clinical_risk_rationale}", color=(0.35, 0.35, 0.38))

    _draw_heading("3. Synthetic Cohort Eligibility Funnel")
    if funnel:
        _draw_lines(
            f"Loaded Synthetic Cohort Size: {total_cohort_size:,} patients\n"
            f"Eligible Candidate Count: {int(funnel.get('final_eligible_count', 0)):,} ({funnel.get('overall_yield_percentage', 0)}% yield)\n"
            f"Screen Failure Rate: {funnel.get('screen_failure_rate', 0)}%"
        )
        for st in (funnel.get("funnel_stages") or [])[:6]:
            _draw_lines(f"- {st.get('stage')}: {st.get('count', 0):,} ({st.get('pass_rate', 0)}%)", indent=54.0, fontsize=9.0)
    else:
        _draw_lines("Cohort funnel simulation was not attached to this export snapshot.")

    _draw_heading(f"4. Schedule of Assessments Summary ({len(proto.visits)} Visits)")
    for v in proto.visits[:20]:
        proc_names = ", ".join(p.name for p in v.procedures[:4])
        extra = f" (+{len(v.procedures) - 4} more)" if len(v.procedures) > 4 else ""
        _draw_lines(f"- Wk {v.week_number:>3} | {v.visit_name} ({v.total_clinic_minutes} min): {proc_names}{extra}", indent=52.0, fontsize=8.8)

    _draw_heading("5. Applied Protocol Amendments & Provenance Caveat")
    _draw_lines(
        f"Applied Amendments in Session: {', '.join(applied_amendment_ids) if applied_amendment_ids else 'None applied (baseline protocol)'}"
    )
    _draw_lines(
        "Provenance Notice: Cohort yields reflect ProtocolShield synthetic DuckDB data and deterministic burden formulas for protocol feasibility planning only.",
        fontsize=8.5,
        color=(0.4, 0.4, 0.42),
    )

    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


@router.post("/export-dossier")
async def export_protocol_dossier_pdf(
    payload: ProtocolDossierExportRequest,
    user: AuthenticatedUser = Depends(require_role(["doctor", "admin"])),
):
    """Generates and returns a binary Unicode-capable PDF Feasibility & Attrition Dossier using PyMuPDF."""
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz  # type: ignore
        except ImportError:
            raise HTTPException(status_code=503, detail="PDF generator (PyMuPDF) is unavailable on this server.")

    proto = payload.protocol
    burden = proto.burden or burden_engine.calculate_protocol_burden(
        proto.visits, study_duration_weeks=proto.study_duration_weeks
    )
    funnel = payload.funnel_data or {}
    generated_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    if not hasattr(fitz, "Story") or not hasattr(fitz, "DocumentWriter"):
        pdf_bytes = _render_helvetica_fallback_pdf(
            fitz=fitz,
            proto=proto,
            burden=burden,
            funnel=funnel,
            user=user,
            generated_utc=generated_utc,
            applied_amendment_ids=list(payload.applied_amendment_ids or []),
            total_cohort_size=payload.total_cohort_size,
        )
    else:
        def _esc(val: Any) -> str:
            return html.escape(_normalize_unicode_pdf_text(val), quote=True)

        funnel_html = ""
        if funnel:
            stage_items = "".join(
                "<div style='margin: 2px 0 2px 10px; font-size: 9pt;'>- "
                f"{_esc(st.get('stage'))}: {_esc(format(int(st.get('count', 0)), ','))} ({_esc(st.get('pass_rate', 0))}%)</div>"
                for st in (funnel.get("funnel_stages") or [])[:6]
            )
            cohort_str = _esc(f"{payload.total_cohort_size:,}")
            elig_str = _esc(format(int(funnel.get("final_eligible_count", 0)), ","))
            funnel_html = (
                f"<p>Loaded Synthetic Cohort Size: {cohort_str} patients<br/>"
                f"Eligible Candidate Count: {elig_str} ({_esc(funnel.get('overall_yield_percentage', 0))}% yield)<br/>"
                f"Screen Failure Rate: {_esc(funnel.get('screen_failure_rate', 0))}%</p>{stage_items}"
            )
        else:
            funnel_html = "<p>Cohort funnel simulation was not attached to this export snapshot.</p>"

        visit_rows = "".join(
            "<div style='margin: 3px 0 3px 8px; font-size: 8.8pt;'>"
            + _esc(
                f"- Wk {v.week_number} | {v.visit_name} ({v.total_clinic_minutes} min): "
                + ", ".join(p.name for p in v.procedures[:4])
                + (f" (+{len(v.procedures) - 4} more)" if len(v.procedures) > 4 else "")
            )
            + "</div>"
            for v in proto.visits[:20]
        )
        peak_wks = ", ".join(f"Wk {w}" for w in (burden.peak_burden_weeks or [])) or "None identified"
        amendments_text = ", ".join(payload.applied_amendment_ids) if payload.applied_amendment_ids else "None applied (baseline protocol)"

        story_html = f"""
        <html>
        <body style="font-family: sans-serif; color: #333840; font-size: 9.5pt; line-height: 1.4;">
          <div style="background-color: #1c1f21; color: #ffffff; padding: 14px 18px; margin-bottom: 14px;">
            <div style="font-size: 13pt; font-weight: bold; margin-bottom: 4px;">PROTOCOLSHIELD FEASIBILITY &amp; ATTRITION DOSSIER</div>
            <div style="font-size: 9.5pt; color: #d9d6d1;">Study ID: {_esc(proto.protocol_id)} &nbsp;|&nbsp; Phase: {_esc(proto.phase)} &nbsp;|&nbsp; Duration: {_esc(proto.study_duration_weeks)} Weeks</div>
            <div style="font-size: 8.5pt; color: #b8b8b8; margin-top: 2px;">Prepared for: {_esc(user.name)} ({_esc(user.role.upper())}) &nbsp;|&nbsp; Generated UTC: {_esc(generated_utc)}</div>
          </div>

          <h2 style="font-size: 11.5pt; color: #1f242b; border-bottom: 1px solid #d1ccc2; padding-bottom: 3px; margin: 12px 0 6px 0;">1. Protocol Overview</h2>
          <p><strong>Title:</strong> {_esc(proto.title)}<br/>
             <strong>Indication:</strong> {_esc(proto.indication)} &nbsp;|&nbsp; <strong>NCT ID:</strong> {_esc(proto.nct_id or 'Not Assigned')}<br/>
             <strong>Target Enrollment:</strong> {_esc(proto.target_enrollment)} &nbsp;|&nbsp; <strong>Extraction Status:</strong> {_esc(proto.extraction_status or 'extracted')}</p>

          <h2 style="font-size: 11.5pt; color: #1f242b; border-bottom: 1px solid #d1ccc2; padding-bottom: 3px; margin: 12px 0 6px 0;">2. Tufts CSDD Patient Burden Index (PBI)</h2>
          <p>Composite PBI Score: {_esc(burden.composite_pbi_score)} / 100 ({_esc(burden.attrition_risk_tier)} Friction)<br/>
             Subscores -&gt; Temporal: {_esc(burden.temporal_burden_score)} | Invasive: {_esc(burden.invasive_burden_score)} | Cognitive: {_esc(burden.cognitive_burden_score)}<br/>
             Scheduled Visits: {_esc(burden.total_study_visits)} | Clinic Dwell: {_esc(burden.total_clinic_hours)} hrs | Blood Draws: {_esc(burden.total_blood_draws)} | Scans: {_esc(burden.total_imaging_scans)} | Biopsies: {_esc(burden.total_biopsies)}<br/>
             Peak Burden Weeks: {_esc(peak_wks)}</p>
          <p style="color: #595961;">Clinical Rationale: {_esc(burden.clinical_risk_rationale)}</p>

          <h2 style="font-size: 11.5pt; color: #1f242b; border-bottom: 1px solid #d1ccc2; padding-bottom: 3px; margin: 12px 0 6px 0;">3. Synthetic Cohort Eligibility Funnel</h2>
          {funnel_html}

          <h2 style="font-size: 11.5pt; color: #1f242b; border-bottom: 1px solid #d1ccc2; padding-bottom: 3px; margin: 12px 0 6px 0;">4. Schedule of Assessments Summary ({len(proto.visits)} Visits)</h2>
          {visit_rows}

          <h2 style="font-size: 11.5pt; color: #1f242b; border-bottom: 1px solid #d1ccc2; padding-bottom: 3px; margin: 12px 0 6px 0;">5. Applied Protocol Amendments &amp; Provenance Caveat</h2>
          <p>Applied Amendments in Session: {_esc(amendments_text)}</p>
          <p style="font-size: 8.5pt; color: #66666b;">Provenance Notice: Cohort yields reflect ProtocolShield synthetic DuckDB data and deterministic burden formulas for protocol feasibility planning only.</p>
        </body>
        </html>
        """

        story = fitz.Story(html=story_html)
        buf = io.BytesIO()
        writer = fitz.DocumentWriter(buf)
        mediabox = fitz.Rect(0, 0, 595, 842)
        where = fitz.Rect(42, 36, 553, 804)
        more = 1
        while more:
            dev = writer.begin_page(mediabox)
            more, _ = story.place(where)
            story.draw(dev, None)
            writer.end_page()
        writer.close()

        doc = fitz.open(stream=buf.getvalue(), filetype="pdf")
        try:
            doc.subset_fonts()
        except Exception:
            pass
        pdf_bytes = doc.tobytes(garbage=3, deflate=True)
        doc.close()

    safe_id = re.sub(r"[^A-Za-z0-9._-]+", "_", proto.protocol_id or "protocol").strip("_") or "protocol"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_id}_feasibility_dossier.pdf"'},
    )
