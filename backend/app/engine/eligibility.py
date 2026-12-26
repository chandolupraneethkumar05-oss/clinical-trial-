"""
ProtocolShield Shared Clinical Eligibility & Provenance Rules Engine
Single source of truth shared between individual patient screening and vectorized cohort simulation.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from app.models.patient import CohortFilterCriteria

# Canonical clinical data provenance classifications
PROVENANCE_PATIENT_REPORTED = "patient_reported"
PROVENANCE_INVESTIGATOR_VERIFIED = "investigator_verified"
PROVENANCE_SYNTHETIC_DEMO = "synthetic_demo"
PROVENANCE_UNKNOWN = "unknown"

VALID_PROVENANCES = {
    PROVENANCE_PATIENT_REPORTED,
    PROVENANCE_INVESTIGATOR_VERIFIED,
    PROVENANCE_SYNTHETIC_DEMO,
    PROVENANCE_UNKNOWN,
}


def resolve_patient_provenance(
    user_role: str,
    requested_provenance: Optional[str] = None,
    is_demo_profile: Optional[bool] = None,
    investigator_verified: Optional[bool] = None,
) -> str:
    """
    Establishes clinical data provenance strictly on the server based on
    authenticated role and explicit authorized workflow flags.

    Security invariants:
    - Patients can NEVER mark their own data as investigator-verified.
    - Frontend-supplied 'verified_clinical' / 'investigator_verified' strings are ignored for patients.
    - Synthetic demonstration profiles remain explicitly tagged as 'synthetic_demo'.
    """
    role = (user_role or "").lower().strip()
    req = (requested_provenance or "").lower().strip()

    if is_demo_profile is True or req == PROVENANCE_SYNTHETIC_DEMO:
        return PROVENANCE_SYNTHETIC_DEMO

    if role in {"doctor", "admin"}:
        if investigator_verified is True:
            return PROVENANCE_INVESTIGATOR_VERIFIED
        if req in {PROVENANCE_PATIENT_REPORTED, PROVENANCE_UNKNOWN}:
            return req
        if req in {PROVENANCE_INVESTIGATOR_VERIFIED, "verified_clinical"}:
            # Doctors/admins using explicit authorized clinical submission workflow
            return PROVENANCE_INVESTIGATOR_VERIFIED
        return PROVENANCE_UNKNOWN

    # Patient role: always patient_reported (or unknown if explicitly unknown);
    # NEVER trusted to assert investigator_verified or verified_clinical.
    if req == PROVENANCE_UNKNOWN:
        return PROVENANCE_UNKNOWN
    return PROVENANCE_PATIENT_REPORTED


def stage_matches(patient_stage: str, allowed_stage: str) -> bool:
    """
    Token-aware oncology stage comparison preventing substring false positives
    (e.g. 'Stage II' does NOT match 'Stage IIIB', while 'Stage IV' matches 'Stage IV (Oligometastatic)').
    """
    p_norm = patient_stage.strip().lower()
    a_norm = allowed_stage.strip().lower()
    if not p_norm or not a_norm:
        return False
    if p_norm == a_norm:
        return True
    if a_norm.startswith(p_norm + " ") or a_norm.startswith(p_norm + "("):
        return True
    if p_norm.startswith(a_norm + " ") or p_norm.startswith(a_norm + "("):
        return True
    return False


def cancer_type_matches(patient_cancer_type: str, allowed_type: str) -> bool:
    """
    Symmetric case-insensitive substring comparison for histology/diagnosis filtering
    (e.g., 'NSCLC - Adenocarcinoma' matches 'NSCLC'; 'Breast Cancer - Triple Negative (TNBC)' matches 'TNBC').
    """
    p_norm = patient_cancer_type.strip().lower()
    a_norm = allowed_type.strip().lower()
    if not p_norm or not a_norm:
        return False
    return p_norm == a_norm or a_norm in p_norm or p_norm in a_norm


BILIRUBIN_ULN_REFERENCE_MG_DL = 1.2  # Standard adult total bilirubin ULN (mg/dL)


def compute_max_total_bilirubin_mg_dl(criteria: CohortFilterCriteria) -> tuple[Optional[float], Optional[str]]:
    """Returns (max_total_bilirubin_mg_dl, human_readable_threshold_description) identically for both engines."""
    if criteria.max_total_bilirubin is not None:
        max_bili = float(criteria.max_total_bilirubin)
        return max_bili, f"<= {max_bili:.1f} mg/dL"
    if criteria.max_total_bilirubin_multiplier is not None:
        mult = float(criteria.max_total_bilirubin_multiplier)
        max_bili = round(mult * BILIRUBIN_ULN_REFERENCE_MG_DL, 2)
        return (
            max_bili,
            f"<= {max_bili:.2f} mg/dL ({mult:g}x ULN [ref {BILIRUBIN_ULN_REFERENCE_MG_DL} mg/dL])",
        )
    return None, None


def compute_max_alt_u_l(criteria: CohortFilterCriteria) -> tuple[Optional[float], Optional[str]]:
    """Returns (max_alt_u_l, human_readable_threshold_description) identically for both engines, or (None, None) when unspecified."""
    if criteria.max_alt_u_l is not None:
        max_alt = float(criteria.max_alt_u_l)
        return max_alt, f"<= {max_alt:.0f} U/L"
    if criteria.max_alt_multiplier is not None:
        alt_uln = float(criteria.alt_uln_reference)
        max_alt_mult = float(criteria.max_alt_multiplier)
        max_alt = max_alt_mult * alt_uln
        return max_alt, f"<= {max_alt:.0f} U/L ({max_alt_mult}x ULN [ref {alt_uln} U/L])"
    return None, None


def normalize_filter_criteria(structured_filters: Optional[dict[str, Any]]) -> CohortFilterCriteria:
    """
    Normalizes protocol structured_filters dictionary into a validated CohortFilterCriteria instance
    without silently substituting invented clinical thresholds when keys are omitted or None.
    """
    raw = structured_filters or {}
    clean: dict[str, Any] = {}
    for field_name in CohortFilterCriteria.model_fields:
        if field_name in raw and raw[field_name] is not None:
            clean[field_name] = raw[field_name]
        elif field_name == "allowed_stages" and field_name in raw and raw[field_name] == []:
            clean["allowed_stages"] = []
    return CohortFilterCriteria(**clean)


@dataclass
class CriterionEvaluation:
    criterion: str
    category: str
    status: str  # "PASS" | "FAIL" | "UNKNOWN" | "NEEDS_INVESTIGATOR_REVIEW"
    passed: bool
    patient_value: str
    required_threshold: str
    impact_note: str
    is_hard_rule: bool = False
    is_mandatory: bool = True
    hard_failure_reason: Optional[str] = None
    clinical_parameter: Optional[str] = None


def evaluate_cns_eligibility(
    has_active_brain_mets: Optional[bool],
    has_stable_brain_mets: Optional[bool],
    exclude_active_brain_mets: bool = True,
    allow_stable_brain_mets: bool = True,
) -> CriterionEvaluation:
    """
    Deterministic protocol-driven CNS metastases evaluation.

    Rules:
    - Active brain metastases are evaluated against exclude_active_brain_mets (hard exclusion when True).
    - Stable treated brain metastases are evaluated against allow_stable_brain_mets.
    - Missing active or missing stable CNS information NEVER silently defaults to False;
      it yields NEEDS_INVESTIGATOR_REVIEW (unless another confirmed exclusion already fails).
    """
    if exclude_active_brain_mets and allow_stable_brain_mets:
        required_desc = "No Active CNS Mets (Stable Treated Permitted)"
    elif exclude_active_brain_mets and not allow_stable_brain_mets:
        required_desc = "No Active or Stable CNS Mets"
    elif not exclude_active_brain_mets and allow_stable_brain_mets:
        required_desc = "CNS Mets Permitted by Protocol"
    else:
        required_desc = "No Stable CNS Mets (Active Permitted by Protocol)"

    # 1. Active brain metastases present
    if has_active_brain_mets is True:
        if exclude_active_brain_mets:
            if has_stable_brain_mets is True:
                p_val = "Confirmed Positive: Active CNS Mets (with Prior Treated CNS History)"
            elif has_stable_brain_mets is False:
                p_val = "Confirmed Positive: Active CNS Mets"
            else:
                p_val = "Confirmed Positive: Active CNS Mets (Stable CNS Not Provided)"
            return CriterionEvaluation(
                criterion="Central Nervous System (CNS) Status",
                category="SAFETY_COMORBIDITY",
                status="FAIL",
                passed=False,
                patient_value=p_val,
                required_threshold=required_desc,
                impact_note=(
                    "HARD EXCLUSION: Untreated or active brain metastases exclude participation under protocol criteria. "
                    "This cannot be overridden by overall score."
                ),
                is_hard_rule=True,
                is_mandatory=True,
                hard_failure_reason="Active brain metastases (hard exclusion)",
            )
        # Protocol explicitly permits active brain metastases
        if has_stable_brain_mets is True and not allow_stable_brain_mets:
            return CriterionEvaluation(
                criterion="Central Nervous System (CNS) Status",
                category="SAFETY_COMORBIDITY",
                status="FAIL",
                passed=False,
                patient_value="Confirmed Positive: Active & Stable Treated CNS Mets",
                required_threshold=required_desc,
                impact_note="HARD EXCLUSION: Protocol excludes stable treated brain metastases.",
                is_hard_rule=True,
                is_mandatory=True,
                hard_failure_reason="Stable treated brain metastases excluded by protocol",
            )
        if has_stable_brain_mets is None and not allow_stable_brain_mets:
            return CriterionEvaluation(
                criterion="Central Nervous System (CNS) Status",
                category="SAFETY_COMORBIDITY",
                status="NEEDS_INVESTIGATOR_REVIEW",
                passed=False,
                patient_value="Active CNS Confirmed Positive; Stable CNS Unknown / Not Provided",
                required_threshold=required_desc,
                impact_note="Stable treated CNS history not provided; investigator review required.",
                is_hard_rule=True,
                is_mandatory=True,
            )
        return CriterionEvaluation(
            criterion="Central Nervous System (CNS) Status",
            category="SAFETY_COMORBIDITY",
            status="PASS",
            passed=True,
            patient_value="Confirmed Positive: Active CNS Mets (Permitted by Protocol)",
            required_threshold=required_desc,
            impact_note="Protocol explicitly allows active CNS metastases.",
            is_hard_rule=True,
            is_mandatory=True,
        )

    # 2. Active brain metastases missing (None)
    if has_active_brain_mets is None:
        if has_stable_brain_mets is True and not allow_stable_brain_mets:
            return CriterionEvaluation(
                criterion="Central Nervous System (CNS) Status",
                category="SAFETY_COMORBIDITY",
                status="FAIL",
                passed=False,
                patient_value="Confirmed Positive: Stable Treated CNS (Active CNS Unknown / Not Provided)",
                required_threshold=required_desc,
                impact_note=(
                    "HARD EXCLUSION: Protocol excludes all brain metastases including stable treated CNS lesions. "
                    "Active CNS status is also not documented."
                ),
                is_hard_rule=True,
                is_mandatory=True,
                hard_failure_reason="Stable treated brain metastases excluded by protocol",
            )
        if has_stable_brain_mets is True:
            p_val = "Stable Treated CNS Confirmed; Active CNS Unknown / Not Provided"
        elif has_stable_brain_mets is False:
            p_val = "Active CNS Unknown / Not Provided; Stable CNS Confirmed Negative"
        else:
            p_val = "Unknown / Not Provided (Investigator Verification Required)"
        return CriterionEvaluation(
            criterion="Central Nervous System (CNS) Status",
            category="SAFETY_COMORBIDITY",
            status="NEEDS_INVESTIGATOR_REVIEW",
            passed=False,
            patient_value=p_val,
            required_threshold=required_desc,
            impact_note="Active CNS metastatic status is not documented. Requires brain MRI/CT confirmation by investigator.",
            is_hard_rule=True,
            is_mandatory=True,
        )

    # 3. Active brain metastases explicitly confirmed negative (False)
    if has_stable_brain_mets is None:
        return CriterionEvaluation(
            criterion="Central Nervous System (CNS) Status",
            category="SAFETY_COMORBIDITY",
            status="NEEDS_INVESTIGATOR_REVIEW",
            passed=False,
            patient_value="Active CNS Confirmed Negative; Stable Treated CNS Unknown / Not Provided",
            required_threshold=required_desc,
            impact_note=(
                "Prior treated/stable CNS lesion history is not provided. "
                "Requires investigator verification of CNS imaging history."
            ),
            is_hard_rule=True,
            is_mandatory=True,
        )

    if has_stable_brain_mets is True:
        if allow_stable_brain_mets:
            return CriterionEvaluation(
                criterion="Central Nervous System (CNS) Status",
                category="SAFETY_COMORBIDITY",
                status="PASS",
                passed=True,
                patient_value="Confirmed Stable Treated CNS Mets (No Active CNS)",
                required_threshold=required_desc,
                impact_note="Stable treated brain metastases permitted under protocol guidelines.",
                is_hard_rule=True,
                is_mandatory=True,
            )
        return CriterionEvaluation(
            criterion="Central Nervous System (CNS) Status",
            category="SAFETY_COMORBIDITY",
            status="FAIL",
            passed=False,
            patient_value="Confirmed Stable Treated CNS Mets (No Active CNS)",
            required_threshold=required_desc,
            impact_note="HARD EXCLUSION: Protocol excludes brain metastases; candidate may be eligible under Amendment AMD-03.",
            is_hard_rule=True,
            is_mandatory=True,
            hard_failure_reason="Stable treated brain metastases excluded by protocol",
        )

    # 4. Explicitly confirmed negative for BOTH active and stable CNS metastases
    return CriterionEvaluation(
        criterion="Central Nervous System (CNS) Status",
        category="SAFETY_COMORBIDITY",
        status="PASS",
        passed=True,
        patient_value="Confirmed Negative (No Active or Stable CNS Mets)",
        required_threshold=required_desc,
        impact_note="Confirmed no central nervous system involvement.",
        is_hard_rule=True,
        is_mandatory=True,
    )


def evaluate_patient_against_criteria(
    patient: Any,
    criteria: CohortFilterCriteria,
) -> tuple[list[CriterionEvaluation], list[str], bool]:
    """
    Evaluates a patient profile (PatientScreeningInput, PatientCohortRecord, or compatible object)
    against normalized CohortFilterCriteria using deterministic 4-state logic.
    Returns: (evaluations, hard_exclusion_failures, borderline_egfr)
    """
    checks: list[CriterionEvaluation] = []
    hard_exclusion_failures: list[str] = []

    age = getattr(patient, "age", None)
    primary_cancer_type = getattr(patient, "primary_cancer_type", None)
    cancer_stage = getattr(patient, "cancer_stage", None)
    ecog_score = getattr(patient, "ecog_score", None)
    egfr_ml_min = getattr(patient, "egfr_ml_min", None)
    anc = getattr(patient, "anc", None)
    platelets = getattr(patient, "platelets", None)
    hemoglobin = getattr(patient, "hemoglobin", None)
    total_bilirubin = getattr(patient, "total_bilirubin", None)
    alt_u_l = getattr(patient, "alt_u_l", None)

    prior_lines = getattr(patient, "prior_lines", None)
    if prior_lines is None and hasattr(patient, "prior_lines_therapy"):
        prior_lines = getattr(patient, "prior_lines_therapy", None)

    has_active_brain_mets = getattr(patient, "has_active_brain_mets", None)
    if has_active_brain_mets is None and hasattr(patient, "active_brain_metastases"):
        has_active_brain_mets = getattr(patient, "active_brain_metastases", None)

    has_stable_brain_mets = getattr(patient, "has_stable_brain_mets", None)
    if has_stable_brain_mets is None and hasattr(patient, "stable_treated_brain_mets"):
        has_stable_brain_mets = getattr(patient, "stable_treated_brain_mets", None)

    has_active_autoimmune = getattr(patient, "has_active_autoimmune", None)
    if has_active_autoimmune is None and hasattr(patient, "active_autoimmune_disease"):
        has_active_autoimmune = getattr(patient, "active_autoimmune_disease", None)

    has_egfr_mut = getattr(patient, "has_egfr_sensitizing_mutation", None)
    if has_egfr_mut is None and hasattr(patient, "egfr_mutation"):
        has_egfr_mut = getattr(patient, "egfr_mutation", None)

    has_her2_pos = getattr(patient, "has_her2_positive", None)
    if has_her2_pos is None and hasattr(patient, "her2_positive"):
        has_her2_pos = getattr(patient, "her2_positive", None)

    has_hr_pos = getattr(patient, "has_hormone_receptor_positive", None)
    if has_hr_pos is None and hasattr(patient, "hormone_receptor_positive"):
        has_hr_pos = getattr(patient, "hormone_receptor_positive", None)

    has_bcma_pos = getattr(patient, "has_bcma_positive", None)
    if has_bcma_pos is None and hasattr(patient, "bcma_positive"):
        has_bcma_pos = getattr(patient, "bcma_positive", None)

    pdl1_tps_percent = getattr(patient, "pdl1_tps_percent", None)

    # 1. Age (evaluated ONLY when min_age or max_age is explicitly specified by protocol)
    if criteria.min_age is not None or criteria.max_age is not None:
        if criteria.min_age is not None and criteria.max_age is not None:
            age_thresh = f"{criteria.min_age} - {criteria.max_age} years"
        elif criteria.min_age is not None:
            age_thresh = f">= {criteria.min_age} years"
        else:
            age_thresh = f"<= {criteria.max_age} years"

        if age is None:
            checks.append(CriterionEvaluation(
                criterion="Age Eligibility",
                category="DEMOGRAPHICS",
                status="UNKNOWN",
                passed=False,
                patient_value="Unknown / Not Provided",
                required_threshold=age_thresh,
                impact_note="Age not documented in clinical submission. Requires investigator verification.",
                clinical_parameter="age",
            ))
        else:
            age_ok = (criteria.min_age is None or age >= criteria.min_age) and (
                criteria.max_age is None or age <= criteria.max_age
            )
            checks.append(CriterionEvaluation(
                criterion="Age Eligibility",
                category="DEMOGRAPHICS",
                status="PASS" if age_ok else "FAIL",
                passed=age_ok,
                patient_value=f"{age} years",
                required_threshold=age_thresh,
                impact_note="Within approved trial age range." if age_ok else "Outside study age boundary.",
                clinical_parameter="age",
            ))

    # 1b. Primary Cancer Diagnosis (evaluated whenever protocol specifies target disease AND diagnosis is provided)
    if criteria.target_cancer_types is not None and primary_cancer_type and str(primary_cancer_type).strip():
        target_types = [t.strip() for t in criteria.target_cancer_types if t and t.strip()]
        dx_ok = bool(target_types) and any(cancer_type_matches(str(primary_cancer_type), t) for t in target_types)
        checks.append(CriterionEvaluation(
            criterion="Primary Cancer Diagnosis",
            category="CLINICAL_ONCOLOGY",
            status="PASS" if dx_ok else "FAIL",
            passed=dx_ok,
            patient_value=str(primary_cancer_type).strip(),
            required_threshold=", ".join(target_types) if target_types else "None Allowed",
            impact_note=(
                "Confirmed histological diagnosis matches study disease indication."
                if dx_ok
                else "Histological diagnosis does not match protocol indication."
            ),
            is_mandatory=True,
            clinical_parameter="cancer_type",
        ))

    # 2. Cancer Stage (evaluated ONLY when protocol specifies allowed stages)
    if criteria.allowed_stages is not None:
        allowed_stages = criteria.allowed_stages
        if not cancer_stage or not str(cancer_stage).strip():
            checks.append(CriterionEvaluation(
                criterion="Cancer Stage",
                category="CLINICAL_ONCOLOGY",
                status="UNKNOWN",
                passed=False,
                patient_value="Unknown / Not Provided",
                required_threshold=", ".join(allowed_stages) if allowed_stages else "None Allowed",
                impact_note="Cancer stage unrecorded in profile.",
                clinical_parameter="cancer_stage",
            ))
        else:
            stage_ok = bool(allowed_stages) and any(stage_matches(cancer_stage, s) for s in allowed_stages)
            checks.append(CriterionEvaluation(
                criterion="Cancer Stage",
                category="CLINICAL_ONCOLOGY",
                status="PASS" if stage_ok else "FAIL",
                passed=stage_ok,
                patient_value=cancer_stage,
                required_threshold=", ".join(allowed_stages) if allowed_stages else "None Allowed",
                impact_note="Matching histological staging." if stage_ok else "Stage mismatch for this specific protocol.",
                clinical_parameter="cancer_stage",
            ))

    # 3. ECOG Performance Status (evaluated ONLY when max_ecog is specified)
    if criteria.max_ecog is not None:
        if ecog_score is None:
            checks.append(CriterionEvaluation(
                criterion="ECOG Performance Status",
                category="PHYSICAL_STAMINA",
                status="UNKNOWN",
                passed=False,
                patient_value="Unknown / Not Provided",
                required_threshold=f"ECOG <= {criteria.max_ecog}",
                impact_note="ECOG functional status unrecorded.",
                clinical_parameter="ecog_score",
            ))
        else:
            ecog_ok = ecog_score <= criteria.max_ecog
            checks.append(CriterionEvaluation(
                criterion="ECOG Performance Status",
                category="PHYSICAL_STAMINA",
                status="PASS" if ecog_ok else "FAIL",
                passed=ecog_ok,
                patient_value=f"ECOG {ecog_score}",
                required_threshold=f"ECOG <= {criteria.max_ecog}",
                impact_note="Good functional mobility." if ecog_ok else "Performance fatigue exceeds protocol ceiling.",
                clinical_parameter="ecog_score",
            ))

    # 4. Renal Function (eGFR) (evaluated ONLY when min_egfr is specified)
    borderline_egfr = False
    if criteria.min_egfr is not None:
        if egfr_ml_min is None:
            checks.append(CriterionEvaluation(
                criterion="Renal Clearance (eGFR)",
                category="ORGAN_FUNCTION",
                status="UNKNOWN",
                passed=False,
                patient_value="Unknown / Not Provided",
                required_threshold=f"eGFR >= {criteria.min_egfr:.0f} mL/min",
                impact_note="Renal clearance (eGFR) unrecorded.",
                clinical_parameter="egfr_ml_min",
            ))
        else:
            egfr_ok = egfr_ml_min >= criteria.min_egfr
            borderline_egfr = (not egfr_ok) and (criteria.min_egfr <= 60.0) and (egfr_ml_min >= 50.0)
            egfr_status = "PASS" if egfr_ok else ("NEEDS_INVESTIGATOR_REVIEW" if borderline_egfr else "FAIL")
            egfr_note = (
                "Adequate kidney clearance."
                if egfr_ok
                else (
                    "Borderline renal clearance (eGFR 50-59 mL/min). Candidate may be eligible under proposed Amendment AMD-01."
                    if borderline_egfr
                    else "Renal cutoff not met."
                )
            )
            checks.append(CriterionEvaluation(
                criterion="Renal Clearance (eGFR)",
                category="ORGAN_FUNCTION",
                status=egfr_status,
                passed=egfr_ok,
                patient_value=f"{egfr_ml_min:.1f} mL/min",
                required_threshold=f"eGFR >= {criteria.min_egfr:.0f} mL/min",
                impact_note=egfr_note,
                clinical_parameter="egfr_ml_min",
            ))

    # 5. Hematology: ANC
    if criteria.min_anc is not None:
        if anc is None:
            checks.append(CriterionEvaluation(
                criterion="Absolute Neutrophil Count (ANC)",
                category="HEMATOLOGY",
                status="UNKNOWN",
                passed=False,
                patient_value="Unknown / Not Provided",
                required_threshold=f">= {criteria.min_anc:.0f} /uL",
                impact_note="Absolute Neutrophil Count unrecorded.",
                clinical_parameter="anc_cells_ul",
            ))
        else:
            anc_ok = anc >= criteria.min_anc
            checks.append(CriterionEvaluation(
                criterion="Absolute Neutrophil Count (ANC)",
                category="HEMATOLOGY",
                status="PASS" if anc_ok else "FAIL",
                passed=anc_ok,
                patient_value=f"{anc:.0f} /uL",
                required_threshold=f">= {criteria.min_anc:.0f} /uL",
                impact_note="Adequate bone marrow reserve." if anc_ok else "Low neutrophil count (neutropenia risk).",
                clinical_parameter="anc_cells_ul",
            ))

    # 6. Hematology: Platelets
    if criteria.min_platelets is not None:
        if platelets is None:
            checks.append(CriterionEvaluation(
                criterion="Platelet Count",
                category="HEMATOLOGY",
                status="UNKNOWN",
                passed=False,
                patient_value="Unknown / Not Provided",
                required_threshold=f">= {criteria.min_platelets:.0f} x10^3/uL",
                impact_note="Platelet count unrecorded.",
                clinical_parameter="platelets_k_ul",
            ))
        else:
            plat_ok = platelets >= criteria.min_platelets
            checks.append(CriterionEvaluation(
                criterion="Platelet Count",
                category="HEMATOLOGY",
                status="PASS" if plat_ok else "FAIL",
                passed=plat_ok,
                patient_value=f"{platelets:.0f} x10^3/uL",
                required_threshold=f">= {criteria.min_platelets:.0f} x10^3/uL",
                impact_note=(
                    "Adequate platelet count for systemic therapy."
                    if plat_ok
                    else "Thrombocytopenia: Platelet count below protocol cutoff."
                ),
                clinical_parameter="platelets_k_ul",
            ))

    # 7. Hematology: Hemoglobin
    if criteria.min_hemoglobin is not None:
        if hemoglobin is None:
            checks.append(CriterionEvaluation(
                criterion="Hemoglobin Concentration",
                category="HEMATOLOGY",
                status="UNKNOWN",
                passed=False,
                patient_value="Unknown / Not Provided",
                required_threshold=f">= {criteria.min_hemoglobin:.1f} g/dL",
                impact_note="Hemoglobin concentration unrecorded.",
                clinical_parameter="hemoglobin_g_dl",
            ))
        else:
            hb_ok = hemoglobin >= criteria.min_hemoglobin
            checks.append(CriterionEvaluation(
                criterion="Hemoglobin Concentration",
                category="HEMATOLOGY",
                status="PASS" if hb_ok else "FAIL",
                passed=hb_ok,
                patient_value=f"{hemoglobin:.1f} g/dL",
                required_threshold=f">= {criteria.min_hemoglobin:.1f} g/dL",
                impact_note=(
                    "Hemoglobin adequate for trial intervention."
                    if hb_ok
                    else "Anemia: Hemoglobin below safe protocol threshold."
                ),
                clinical_parameter="hemoglobin_g_dl",
            ))

    # 8. Hepatic: Total Bilirubin (supports explicit mg/dL or x ULN)
    max_bili, bili_thresh_desc = compute_max_total_bilirubin_mg_dl(criteria)
    if max_bili is not None and bili_thresh_desc is not None:
        if total_bilirubin is None:
            checks.append(CriterionEvaluation(
                criterion="Total Bilirubin",
                category="HEPATIC_FUNCTION",
                status="UNKNOWN",
                passed=False,
                patient_value="Unknown / Not Provided",
                required_threshold=bili_thresh_desc,
                impact_note="Total bilirubin unrecorded.",
                clinical_parameter="total_bilirubin_mg_dl",
            ))
        else:
            bili_ok = total_bilirubin <= max_bili
            checks.append(CriterionEvaluation(
                criterion="Total Bilirubin",
                category="HEPATIC_FUNCTION",
                status="PASS" if bili_ok else "FAIL",
                passed=bili_ok,
                patient_value=f"{total_bilirubin:.1f} mg/dL",
                required_threshold=bili_thresh_desc,
                impact_note=(
                    "Bilirubin clearance within safe limits."
                    if bili_ok
                    else "Hyperbilirubinemia: Hepatic clearance impaired."
                ),
                clinical_parameter="total_bilirubin_mg_dl",
            ))

    # 9. Hepatic: ALT Transaminase
    max_alt, alt_thresh_desc = compute_max_alt_u_l(criteria)
    if max_alt is not None and alt_thresh_desc is not None:
        if alt_u_l is None:
            checks.append(CriterionEvaluation(
                criterion="Alanine Aminotransferase (ALT)",
                category="HEPATIC_FUNCTION",
                status="UNKNOWN",
                passed=False,
                patient_value="Unknown / Not Provided",
                required_threshold=alt_thresh_desc,
                impact_note="Alanine Aminotransferase (ALT) level unrecorded. Requires lab draw.",
                clinical_parameter="alt_u_l",
            ))
        else:
            alt_ok = alt_u_l <= max_alt
            checks.append(CriterionEvaluation(
                criterion="Alanine Aminotransferase (ALT)",
                category="HEPATIC_FUNCTION",
                status="PASS" if alt_ok else "FAIL",
                passed=alt_ok,
                patient_value=f"{alt_u_l:.0f} U/L",
                required_threshold=alt_thresh_desc,
                impact_note=(
                    "Liver enzyme transaminase within acceptable parameters."
                    if alt_ok
                    else "Elevated ALT transaminase exceeds safety threshold."
                ),
                clinical_parameter="alt_u_l",
            ))

    # 10. Prior Lines of Therapy
    if criteria.min_prior_lines is not None or criteria.max_prior_lines is not None:
        min_lines = criteria.min_prior_lines
        max_lines = criteria.max_prior_lines
        if min_lines is not None and max_lines is not None:
            lines_thresh = f"{min_lines} - {max_lines} prior lines" if min_lines > 0 else f"<= {max_lines} prior lines"
        elif min_lines is not None:
            lines_thresh = f">= {min_lines} prior lines"
        else:
            lines_thresh = f"<= {max_lines} prior lines"

        if prior_lines is None:
            checks.append(CriterionEvaluation(
                criterion="Prior Lines of Systemic Therapy",
                category="TREATMENT_HISTORY",
                status="UNKNOWN",
                passed=False,
                patient_value="Unknown / Not Provided",
                required_threshold=lines_thresh,
                impact_note="Prior lines of therapy unrecorded.",
                clinical_parameter="prior_lines",
            ))
        else:
            lines_ok = (min_lines is None or prior_lines >= min_lines) and (
                max_lines is None or prior_lines <= max_lines
            )
            if lines_ok:
                lines_note = "Eligible treatment line history."
            elif min_lines is not None and prior_lines < min_lines:
                lines_note = f"Below minimum required prior systemic therapy lines (>= {min_lines})."
            else:
                lines_note = f"Exceeds maximum prior therapy line allowance (<= {max_lines})."
            checks.append(CriterionEvaluation(
                criterion="Prior Lines of Systemic Therapy",
                category="TREATMENT_HISTORY",
                status="PASS" if lines_ok else "FAIL",
                passed=lines_ok,
                patient_value=f"{prior_lines} prior lines",
                required_threshold=lines_thresh,
                impact_note=lines_note,
                clinical_parameter="prior_lines",
            ))

    # 11. CNS Metastases (evaluated ONLY when CNS rules are specified by protocol)
    if criteria.exclude_active_brain_mets is not None or criteria.allow_stable_brain_mets is not None:
        excl_active = True if criteria.exclude_active_brain_mets is None else bool(criteria.exclude_active_brain_mets)
        allow_stable = True if criteria.allow_stable_brain_mets is None else bool(criteria.allow_stable_brain_mets)
        cns_eval = evaluate_cns_eligibility(
            has_active_brain_mets=has_active_brain_mets,
            has_stable_brain_mets=has_stable_brain_mets,
            exclude_active_brain_mets=excl_active,
            allow_stable_brain_mets=allow_stable,
        )
        cns_eval.clinical_parameter = "has_active_brain_mets"
        if cns_eval.hard_failure_reason:
            hard_exclusion_failures.append(cns_eval.hard_failure_reason)
        checks.append(cns_eval)

    # 12. Autoimmune Disease Status (evaluated ONLY when protocol specifies autoimmune policy)
    if criteria.exclude_active_autoimmune is not None:
        exclude_autoimmune = criteria.exclude_active_autoimmune
        if has_active_autoimmune is None:
            auto_status = "NEEDS_INVESTIGATOR_REVIEW"
            auto_ok = False
            auto_value = "Unknown / Not Provided (Investigator Review Required)"
            auto_note = "Autoimmune history undocumented. Requires medical records review."
        elif has_active_autoimmune is True and exclude_autoimmune:
            auto_status = "FAIL"
            auto_ok = False
            auto_value = "Confirmed Positive (Active Autoimmune Disease)"
            hard_exclusion_failures.append("Active autoimmune disease (hard exclusion)")
            auto_note = "HARD EXCLUSION: Active systemic autoimmune disease requires exclusion under immunotherapy safety guidelines."
        elif has_active_autoimmune is True:
            auto_status = "PASS"
            auto_ok = True
            auto_value = "Confirmed Positive (Permitted by Protocol)"
            auto_note = "Autoimmune history permitted under protocol criteria."
        else:
            auto_status = "PASS"
            auto_ok = True
            auto_value = "Confirmed Negative (No Active Autoimmune)"
            auto_note = "Confirmed no active autoimmune contraindications."

        checks.append(CriterionEvaluation(
            criterion="Autoimmune Disease Status",
            category="SAFETY_COMORBIDITY",
            status=auto_status,
            passed=auto_ok,
            patient_value=auto_value,
            required_threshold="No Active Autoimmune" if exclude_autoimmune else "Allowed",
            impact_note=auto_note,
            is_hard_rule=True,
            is_mandatory=True,
            clinical_parameter="has_active_autoimmune",
        ))

    # 13. Molecular Biomarker: EGFR Mutation (only when protocol targets EGFR wild-type)
    if criteria.target_biomarker_egfr_negative:
        if has_egfr_mut is None:
            egfr_mut_status = "NEEDS_INVESTIGATOR_REVIEW"
            egfr_mut_ok = False
            egfr_mut_value = "Unknown / Not Provided (Investigator Review Required)"
            egfr_mut_note = "EGFR molecular pathology status pending."
        elif has_egfr_mut is True:
            egfr_mut_status = "FAIL"
            egfr_mut_ok = False
            egfr_mut_value = "Confirmed Positive (EGFR Sensitizing Mutation)"
            egfr_mut_note = "EGFR sensitizing mutation excludes participation."
        else:
            egfr_mut_status = "PASS"
            egfr_mut_ok = True
            egfr_mut_value = "Confirmed Negative (EGFR Wild-Type)"
            egfr_mut_note = "Matches wild-type protocol requirement."

        checks.append(CriterionEvaluation(
            criterion="EGFR Mutation Status",
            category="MOLECULAR_BIOMARKER",
            status=egfr_mut_status,
            passed=egfr_mut_ok,
            patient_value=egfr_mut_value,
            required_threshold="EGFR Negative (Wild-Type)",
            impact_note=egfr_mut_note,
            is_mandatory=True,
            clinical_parameter="biomarker_egfr_positive",
        ))

    # 14. Molecular Biomarker: PD-L1 TPS Expression
    if criteria.min_pdl1_tps is not None:
        min_pdl1 = float(criteria.min_pdl1_tps)
        if pdl1_tps_percent is None:
            pdl1_status = "NEEDS_INVESTIGATOR_REVIEW"
            pdl1_ok = False
            pdl1_value = "Unknown / Not Provided"
            pdl1_note = "PD-L1 IHC expression unrecorded."
        else:
            pdl1_ok = pdl1_tps_percent >= min_pdl1
            pdl1_status = "PASS" if pdl1_ok else "FAIL"
            pdl1_value = f"{pdl1_tps_percent:.1f}%"
            pdl1_note = (
                "Meets biomarker expression cutoff."
                if pdl1_ok
                else f"Below minimum required PD-L1 expression ({min_pdl1:.0f}%)."
            )

        checks.append(CriterionEvaluation(
            criterion="PD-L1 Expression (TPS)",
            category="MOLECULAR_BIOMARKER",
            status=pdl1_status,
            passed=pdl1_ok,
            patient_value=pdl1_value,
            required_threshold=f">= {min_pdl1:.1f}%",
            impact_note=pdl1_note,
            is_mandatory=True,
            clinical_parameter="pdl1_tps_pct",
        ))

    # 15. Molecular Biomarker: HER2 Negative (e.g., TNBC)
    if criteria.target_biomarker_her2_negative:
        if has_her2_pos is None:
            her2_status = "NEEDS_INVESTIGATOR_REVIEW"
            her2_ok = False
            her2_val = "Unknown / Not Provided (Investigator Review Required)"
            her2_note = "HER2 IHC/FISH biomarker status is not documented."
        elif has_her2_pos is True:
            her2_status = "FAIL"
            her2_ok = False
            her2_val = "Confirmed Positive (HER2+)"
            her2_note = "HER2-positive disease excludes Triple-Negative cohort eligibility."
        else:
            her2_status = "PASS"
            her2_ok = True
            her2_val = "Confirmed Negative (HER2-)"
            her2_note = "Confirmed HER2-negative receptor status."

        checks.append(CriterionEvaluation(
            criterion="HER2 Receptor Status",
            category="MOLECULAR_BIOMARKER",
            status=her2_status,
            passed=her2_ok,
            patient_value=her2_val,
            required_threshold="HER2 Negative",
            impact_note=her2_note,
            is_mandatory=True,
            clinical_parameter="biomarker_her2_positive",
        ))

    # 16. Molecular Biomarker: Hormone Receptor Negative (ER-/PR-)
    if criteria.target_biomarker_hormone_receptor_negative:
        if has_hr_pos is None:
            hr_status = "NEEDS_INVESTIGATOR_REVIEW"
            hr_ok = False
            hr_val = "Unknown / Not Provided (Investigator Review Required)"
            hr_note = "ER/PR hormone receptor status is not documented."
        elif has_hr_pos is True:
            hr_status = "FAIL"
            hr_ok = False
            hr_val = "Confirmed Positive (ER+ or PR+)"
            hr_note = "Hormone receptor-positive disease excludes TNBC protocol eligibility."
        else:
            hr_status = "PASS"
            hr_ok = True
            hr_val = "Confirmed Negative (ER-/PR-)"
            hr_note = "Confirmed hormone receptor-negative status."

        checks.append(CriterionEvaluation(
            criterion="Hormone Receptor Status (ER/PR)",
            category="MOLECULAR_BIOMARKER",
            status=hr_status,
            passed=hr_ok,
            patient_value=hr_val,
            required_threshold="ER/PR Negative",
            impact_note=hr_note,
            is_mandatory=True,
            clinical_parameter="biomarker_hr_positive",
        ))

    # 17. Molecular Biomarker: BCMA Positive (e.g., Multiple Myeloma bispecific/CAR-T)
    if criteria.target_biomarker_bcma_positive:
        if has_bcma_pos is None:
            bcma_status = "NEEDS_INVESTIGATOR_REVIEW"
            bcma_ok = False
            bcma_val = "Unknown / Not Provided (Investigator Review Required)"
            bcma_note = "BCMA marrow IHC/flow cytometry expression is not documented."
        elif has_bcma_pos is False:
            bcma_status = "FAIL"
            bcma_ok = False
            bcma_val = "Confirmed Negative (BCMA-)"
            bcma_note = "Confirmed absence of BCMA target antigen."
        else:
            bcma_status = "PASS"
            bcma_ok = True
            bcma_val = "Confirmed Positive (BCMA+)"
            bcma_note = "Confirmed BCMA target expression for bispecific therapy."

        checks.append(CriterionEvaluation(
            criterion="BCMA Expression Status",
            category="MOLECULAR_BIOMARKER",
            status=bcma_status,
            passed=bcma_ok,
            patient_value=bcma_val,
            required_threshold="BCMA Positive",
            impact_note=bcma_note,
            is_mandatory=True,
            clinical_parameter="biomarker_bcma_positive",
        ))

    # 18. C-11: ALK Rearrangement Exclusion
    if criteria.exclude_alk_rearrangement is True:
        alk_val = getattr(patient, "alk_rearrangement", None)
        if alk_val is None:
            alk_status, alk_ok, alk_pv = "NEEDS_INVESTIGATOR_REVIEW", False, "Unknown / Not Provided (Investigator Review Required)"
            alk_note = "ALK rearrangement status undocumented. Requires molecular pathology review."
        elif alk_val is True:
            alk_status, alk_ok, alk_pv = "FAIL", False, "Confirmed Positive (ALK Rearranged)"
            alk_note = "ALK rearrangement excludes participation under protocol criteria."
            hard_exclusion_failures.append("ALK rearrangement (hard exclusion)")
        else:
            alk_status, alk_ok, alk_pv = "PASS", True, "Confirmed Negative (ALK Wild-Type)"
            alk_note = "No ALK rearrangement detected."
        checks.append(CriterionEvaluation(
            criterion="ALK Rearrangement Status",
            category="MOLECULAR_BIOMARKER",
            status=alk_status,
            passed=alk_ok,
            patient_value=alk_pv,
            required_threshold="ALK Negative",
            impact_note=alk_note,
            is_hard_rule=True,
            is_mandatory=True,
            clinical_parameter="alk_rearrangement",
        ))

    # 19. C-11: KRAS G12C Inclusion
    if criteria.require_kras_g12c is True:
        kras_val = getattr(patient, "kras_g12c", None)
        if kras_val is None:
            kras_status, kras_ok, kras_pv = "NEEDS_INVESTIGATOR_REVIEW", False, "Unknown / Not Provided (Investigator Review Required)"
            kras_note = "KRAS G12C mutation status undocumented."
        elif kras_val is False:
            kras_status, kras_ok, kras_pv = "FAIL", False, "Confirmed Negative (No KRAS G12C)"
            kras_note = "Protocol requires documented KRAS G12C mutation."
        else:
            kras_status, kras_ok, kras_pv = "PASS", True, "Confirmed Positive (KRAS G12C)"
            kras_note = "Matches KRAS G12C molecular inclusion requirement."
        checks.append(CriterionEvaluation(
            criterion="KRAS G12C Mutation Status",
            category="MOLECULAR_BIOMARKER",
            status=kras_status,
            passed=kras_ok,
            patient_value=kras_pv,
            required_threshold="KRAS G12C Positive",
            impact_note=kras_note,
            is_mandatory=True,
            clinical_parameter="kras_g12c",
        ))

    # 20. C-11: Prior Checkpoint Inhibitor Exclusion
    if criteria.exclude_prior_checkpoint_inhibitor is True:
        io_val = getattr(patient, "prior_checkpoint_inhibitor", None)
        if io_val is None:
            io_status, io_ok, io_pv = "NEEDS_INVESTIGATOR_REVIEW", False, "Unknown / Not Provided (Investigator Review Required)"
            io_note = "Prior immune checkpoint inhibitor exposure undocumented."
        elif io_val is True:
            io_status, io_ok, io_pv = "FAIL", False, "Prior Checkpoint Inhibitor Exposure"
            io_note = "Prior PD-1/PD-L1/CTLA-4 checkpoint inhibitor therapy excludes participation."
            hard_exclusion_failures.append("Prior checkpoint inhibitor exposure (hard exclusion)")
        else:
            io_status, io_ok, io_pv = "PASS", True, "IO-Naive (No Prior Checkpoint Inhibitor)"
            io_note = "No prior checkpoint inhibitor exposure."
        checks.append(CriterionEvaluation(
            criterion="Prior Checkpoint Inhibitor Exposure",
            category="TREATMENT_HISTORY",
            status=io_status,
            passed=io_ok,
            patient_value=io_pv,
            required_threshold="No Prior Checkpoint Inhibitor",
            impact_note=io_note,
            is_hard_rule=True,
            is_mandatory=True,
            clinical_parameter="prior_checkpoint_inhibitor",
        ))

    # 21. C-11: NYHA Heart Failure Class Maximum
    if criteria.max_nyha_class is not None:
        nyha_val = getattr(patient, "nyha_heart_failure_class", None)
        if nyha_val is None:
            nyha_status, nyha_ok, nyha_pv = "NEEDS_INVESTIGATOR_REVIEW", False, "Unknown / Not Provided (Investigator Review Required)"
            nyha_note = "NYHA functional heart failure class undocumented."
        elif int(nyha_val) > int(criteria.max_nyha_class):
            nyha_status, nyha_ok, nyha_pv = "FAIL", False, f"NYHA Class {int(nyha_val)}"
            nyha_note = f"NYHA Class {int(nyha_val)} exceeds maximum permitted Class {int(criteria.max_nyha_class)}."
            hard_exclusion_failures.append(f"NYHA Class {int(nyha_val)} exceeds protocol maximum {int(criteria.max_nyha_class)}")
        else:
            nyha_status, nyha_ok, nyha_pv = "PASS", True, f"NYHA Class {int(nyha_val)}"
            nyha_note = "Within permitted cardiac functional class threshold."
        checks.append(CriterionEvaluation(
            criterion="NYHA Heart Failure Class",
            category="SAFETY_COMORBIDITY",
            status=nyha_status,
            passed=nyha_ok,
            patient_value=nyha_pv,
            required_threshold=f"<= Class {int(criteria.max_nyha_class)}",
            impact_note=nyha_note,
            is_hard_rule=True,
            is_mandatory=True,
            clinical_parameter="nyha_heart_failure_class",
        ))

    return checks, hard_exclusion_failures, borderline_egfr
