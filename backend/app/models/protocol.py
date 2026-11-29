"""
ProtocolShield Protocol & Schedule of Assessments Models
"""
from typing import Optional, Any
from pydantic import BaseModel, Field
from app.models.burden import ProtocolVisit, PatientBurdenBreakdown


class StructuredCriterion(BaseModel):
    criterion_id: str
    description: str
    criterion_type: str = "INCLUSION"  # "INCLUSION" | "EXCLUSION" | "CONFLICT" | "MISSING"
    clinical_parameter: str
    comparator: str = ">="  # ">=", "<=", "==", "IN", "!=", "UNSPECIFIED"
    threshold: Any = None
    unit: Optional[str] = None
    is_required: bool = True
    is_hard_rule: bool = False
    source_section: Optional[str] = None
    source_type: str = "UNKNOWN"  # "PDF_EXTRACTED" | "AI_EXTRACTED" | "HUMAN_VERIFIED" | "SYNTHETIC_DEMO" | "UNKNOWN"
    source_page: Optional[int] = None
    source_text: Optional[str] = None
    extraction_method: str = "unknown"  # "deterministic_regex" | "gemini_ai" | "human_review" | "synthetic_template" | "unknown"
    extraction_confidence: Optional[float] = None
    confidence_calibrated: bool = False
    validation_status: str = "UNVALIDATED"  # "VALIDATED" | "AI_EXTRACTED" | "UNEXTRACTED" | "AMBIGUOUS" | "HEURISTIC" | "UNVALIDATED"
    review_status: str = "NEEDS_REVIEW"  # "VERIFIED" | "NEEDS_REVIEW" | "UNEXTRACTED" | "AMBIGUOUS"
    conflict_details: Optional[str] = None
    verified_by: Optional[str] = None
    verified_by_role: Optional[str] = None
    verified_at: Optional[str] = None
    amendment_id: Optional[str] = None
    proposal_source: Optional[str] = None
    applied_by: Optional[str] = None
    applied_at: Optional[str] = None
    missing_data_behavior: str = "NEEDS_INVESTIGATOR_REVIEW"  # "UNKNOWN" | "NEEDS_INVESTIGATOR_REVIEW"


class ProtocolEligibilityCriteria(BaseModel):
    inclusion_criteria: list[str] = Field(default_factory=list)
    exclusion_criteria: list[str] = Field(default_factory=list)
    structured_filters: dict = Field(default_factory=dict, description="Normalized machine-readable filters")
    criteria: list[StructuredCriterion] = Field(default_factory=list, description="Structured criteria with validation provenance")
    extraction_warnings: list[str] = Field(default_factory=list)
    has_unverified_criteria: bool = False
    has_conflicting_criteria: bool = False
    missing_required_domains: list[str] = Field(default_factory=list)
    criteria_verified_by: Optional[str] = None
    criteria_verified_at: Optional[str] = None


class ClinicalTrialProtocol(BaseModel):
    protocol_id: str = Field(..., description="Internal sponsor trial identifier")
    nct_id: Optional[str] = Field(None, description="ClinicalTrials.gov identifier if applicable")
    title: str = Field(..., description="Official protocol title")
    phase: str = Field(default="Unspecified", description="Clinical phase (Phase I, II, III, IV, or Unspecified)")
    indication: str = Field(default="Unspecified", description="Target therapeutic indication")
    study_duration_weeks: Optional[int] = Field(default=None, ge=4, le=156)
    target_enrollment: Optional[int] = Field(default=None, ge=1, le=50000)

    # Schedule of Assessments (SoA)
    visits: list[ProtocolVisit] = Field(default_factory=list)

    # Eligibility & Filtering
    eligibility: ProtocolEligibilityCriteria = Field(default_factory=ProtocolEligibilityCriteria)

    # Computed Burden Analytics
    burden: Optional[PatientBurdenBreakdown] = None

    # Ingestion Metadata
    source_filename: Optional[str] = None
    extracted_page_count: Optional[int] = None
    extraction_status: Optional[str] = Field(
        "extracted",
        description="Extraction quality: 'extracted' | 'gemini_structured' | 'partial_extraction' | 'ocr_required' | 'extraction_failed' | 'human_verified' | 'heuristic_fallback' | 'synthetic_demo'",
    )
    extraction_notes: Optional[str] = Field(None, description="Diagnostic notes about document parsing")
    persistence_status: Optional[str] = Field(default=None, description="'persisted' | 'session_only_template' | 'failed'")
    persisted_to_db: Optional[bool] = Field(default=None, description="Whether latest state was durably written to DuckDB")
    amendment_history: list[dict[str, Any]] = Field(default_factory=list, description="Traceable applied amendment proposal history")
