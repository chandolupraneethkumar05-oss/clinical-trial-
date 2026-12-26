"""
ProtocolShield Synthetic Patient & Clinical Phenotype Models
Structured according to FHIR R4 clinical observation & oncology profiles.
"""
import math
from typing import Optional
from pydantic import BaseModel, Field, field_validator, model_validator


def _require_finite(value: Optional[float], field_name: str) -> Optional[float]:
    if value is not None and not math.isfinite(value):
        raise ValueError(f"{field_name} must be a finite numeric value.")
    return value


class PatientCohortRecord(BaseModel):
    patient_id: str = Field(..., description="Unique de-identified synthetic patient ID")
    age: int = Field(..., ge=18, le=95, description="Patient age in years")
    gender: str = Field(..., description="Biological sex (Male, Female)")
    race_ethnicity: str = Field(..., description="Self-reported demographic category")
    rurality: str = Field(..., description="Residential classification: Urban, Suburban, Rural")
    
    # Clinical Oncology Profile
    primary_cancer_type: str = Field(default="NSCLC", description="Histological cancer subtype")
    cancer_stage: str = Field(..., description="TNM Stage (e.g. Stage IIIB, Stage IV)")
    ecog_score: int = Field(..., ge=0, le=4, description="ECOG Performance Status (0=Asymptomatic to 4=Bedbound)")
    
    # Molecular & Biomarker Alterations
    egfr_mutation: bool = Field(default=False, description="Presence of sensitizing EGFR mutation (Ex19del/L858R)")
    alk_rearrangement: bool = Field(default=False, description="Presence of ALK fusion oncogene")
    kras_g12c: bool = Field(default=False, description="KRAS p.G12C activating mutation")
    pdl1_tps_percent: float = Field(..., ge=0.0, le=100.0, description="PD-L1 Tumor Proportion Score percentage")
    
    # Hematologic & Hepatorenal Biomarker Labs
    anc: float = Field(..., description="Absolute Neutrophil Count (cells/uL, normal > 1500)")
    platelets: float = Field(..., description="Platelet count (x10^3/uL, normal 150-450)")
    hemoglobin: float = Field(..., description="Hemoglobin concentration (g/dL, normal 12-16)")
    egfr_ml_min: float = Field(..., description="Estimated Glomerular Filtration Rate (mL/min/1.73m2, normal > 60)")
    serum_creatinine: float = Field(..., description="Serum Creatinine (mg/dL)")
    alt_u_l: float = Field(..., description="Alanine Aminotransferase (U/L, normal 7-56)")
    ast_u_l: float = Field(..., description="Aspartate Aminotransferase (U/L, normal 10-40)")
    total_bilirubin: float = Field(..., description="Total Bilirubin (mg/dL, normal 0.2-1.2)")
    
    # Clinical History & Comorbidities
    prior_lines_therapy: int = Field(..., ge=0, le=10, description="Number of prior lines of systemic therapy")
    prior_checkpoint_inhibitor: bool = Field(default=False, description="Previous exposure to anti-PD1/PD-L1")
    active_brain_metastases: bool = Field(default=False, description="Untreated or active central nervous system metastases")
    stable_treated_brain_mets: bool = Field(default=False, description="Radiologically stable treated CNS lesions")
    active_autoimmune_disease: bool = Field(default=False, description="History of active systemic autoimmune disease requiring steroids")
    nyha_heart_failure_class: int = Field(default=0, ge=0, le=4, description="NYHA Heart Failure Functional Class")
    
    # Socioeconomic & Travel Friction Factors
    distance_to_center_miles: float = Field(..., ge=1.0, le=200.0, description="Distance from residence to clinical trial investigative site")
    caregiver_accompanied: bool = Field(default=True, description="Whether patient has dedicated family/caregiver support for visits")
    her2_positive: Optional[bool] = Field(default=None, description="HER2 overexpression/amplification status (Breast Cancer)")
    hormone_receptor_positive: Optional[bool] = Field(default=None, description="ER/PR hormone receptor positive status (Breast Cancer)")
    bcma_positive: Optional[bool] = Field(default=None, description="BCMA surface expression confirmed positive (Multiple Myeloma)")


class CohortFilterCriteria(BaseModel):
    """Filter criteria passed to simulate real-time patient eligibility. Nullable fields stay unset when unspecified."""
    min_age: Optional[int] = Field(default=None, ge=0, le=120)
    max_age: Optional[int] = Field(default=None, ge=0, le=120)
    target_cancer_types: Optional[list[str]] = Field(default=None, description="Optional target cancer type substrings/labels")
    allowed_stages: Optional[list[str]] = Field(default=None)
    max_ecog: Optional[int] = Field(default=None, ge=0, le=4)
    min_anc: Optional[float] = Field(default=None, ge=0.0)
    min_platelets: Optional[float] = Field(default=None, ge=0.0)
    min_hemoglobin: Optional[float] = Field(default=None, ge=0.0)
    min_egfr: Optional[float] = Field(default=None, ge=0.0, le=200.0)
    max_total_bilirubin: Optional[float] = Field(default=None, ge=0.0)
    max_total_bilirubin_multiplier: Optional[float] = Field(default=None, ge=0.0)  # Multiple of ULN (ref 1.2 mg/dL)
    max_alt_multiplier: Optional[float] = Field(default=None, ge=0.0)  # Multiple of Upper Limit of Normal (ULN)
    max_alt_u_l: Optional[float] = Field(default=None, ge=0.0)  # Explicit ALT threshold in U/L if specified by protocol
    alt_uln_reference: float = Field(default=56.0, gt=0.0)  # Documented adult clinical reference standard ULN (U/L)
    min_prior_lines: Optional[int] = Field(default=None, ge=0, le=10)
    max_prior_lines: Optional[int] = Field(default=None, ge=0, le=10)
    exclude_active_brain_mets: Optional[bool] = Field(default=None)
    allow_stable_brain_mets: Optional[bool] = Field(default=None)
    exclude_active_autoimmune: Optional[bool] = Field(default=None)
    target_biomarker_egfr_negative: Optional[bool] = Field(default=None)
    target_biomarker_her2_negative: Optional[bool] = Field(default=None)
    target_biomarker_hormone_receptor_negative: Optional[bool] = Field(default=None)
    target_biomarker_bcma_positive: Optional[bool] = Field(default=None)
    min_pdl1_tps: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    exclude_alk_rearrangement: Optional[bool] = Field(default=None)
    require_kras_g12c: Optional[bool] = Field(default=None)
    exclude_prior_checkpoint_inhibitor: Optional[bool] = Field(default=None)
    max_nyha_class: Optional[int] = Field(default=None, ge=0, le=4)

    @field_validator(
        "min_anc",
        "min_platelets",
        "min_hemoglobin",
        "min_egfr",
        "max_total_bilirubin",
        "max_total_bilirubin_multiplier",
        "max_alt_multiplier",
        "max_alt_u_l",
        "alt_uln_reference",
        "min_pdl1_tps",
    )
    @classmethod
    def check_finite_floats(cls, v: Optional[float], info) -> Optional[float]:
        return _require_finite(v, info.field_name)

    @model_validator(mode="after")
    def validate_bounds(self) -> "CohortFilterCriteria":
        if self.min_age is not None and self.max_age is not None and self.min_age > self.max_age:
            raise ValueError(f"min_age ({self.min_age}) cannot exceed max_age ({self.max_age}).")
        if (
            self.min_prior_lines is not None
            and self.max_prior_lines is not None
            and self.min_prior_lines > self.max_prior_lines
        ):
            raise ValueError(
                f"min_prior_lines ({self.min_prior_lines}) cannot exceed max_prior_lines ({self.max_prior_lines})."
            )
        return self
