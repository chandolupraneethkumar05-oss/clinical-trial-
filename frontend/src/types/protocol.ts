export interface Procedure {
  name: string;
  category: 'non_invasive' | 'minimally_invasive' | 'moderately_invasive' | 'highly_invasive';
  invasiveness_weight: number;
  estimated_duration_minutes: number;
  fasting_required: boolean;
  sedation_or_recovery_required?: boolean;
}

export interface Visit {
  visit_id: string;
  week_number: number;
  visit_name: string;
  procedures: Procedure[];
  is_mandatory: boolean;
  inpatient_stay: boolean;
}

export interface BurdenBreakdown {
  composite_pbi_score: number;
  temporal_burden_score: number;
  invasive_burden_score: number;
  cognitive_burden_score: number;
  total_study_visits: number;
  total_clinic_hours: number;
  total_blood_draws: number;
  total_imaging_scans: number;
  total_biopsies: number;
  peak_burden_weeks: number[];
  attrition_risk_tier: 'Low' | 'Moderate' | 'High' | 'Severe';
  clinical_risk_rationale: string;
}

export interface StructuredCriterion {
  criterion_id: string;
  description: string;
  criterion_type: string;
  clinical_parameter: string;
  comparator?: string;
  threshold?: unknown;
  unit?: string | null;
  is_required?: boolean;
  is_hard_rule?: boolean;
  source_section?: string | null;
  source_type?: 'PDF_EXTRACTED' | 'AI_EXTRACTED' | 'HUMAN_VERIFIED' | 'SYNTHETIC_DEMO' | 'UNKNOWN' | string;
  source_page?: number | null;
  source_text?: string | null;
  extraction_method?: string;
  extraction_confidence?: number | null;
  confidence_calibrated?: boolean;
  validation_status: string;
  review_status?: 'VERIFIED' | 'NEEDS_REVIEW' | 'UNEXTRACTED' | 'AMBIGUOUS' | string;
  conflict_details?: string | null;
  verified_by?: string | null;
  verified_by_role?: string | null;
  verified_at?: string | null;
  amendment_id?: string | null;
  proposal_source?: string | null;
  applied_by?: string | null;
  applied_at?: string | null;
}

export interface AmendmentHistoryRecord {
  amendment_id?: string;
  category?: string;
  title?: string;
  proposed_clause?: string;
  filter_mutations?: Record<string, any>;
  proposal_source?: string;
  applied_by?: string | null;
  applied_by_role?: string | null;
  applied_at?: string | null;
  human_approved?: boolean;
  reviewer_id?: string | null;
  reviewer_name?: string | null;
  reviewer_role?: string | null;
  approval_timestamp?: string | null;
  review_status?: string;
}

export interface ClinicalProtocol {
  protocol_id: string;
  nct_id?: string | null;
  title: string;
  phase: string;
  indication: string;
  study_duration_weeks: number | null;
  target_enrollment: number | null;
  visits: Visit[];
  eligibility: {
    inclusion_criteria: string[];
    exclusion_criteria: string[];
    structured_filters: Record<string, any>;
    criteria?: StructuredCriterion[];
    extraction_warnings?: string[];
    has_unverified_criteria?: boolean;
    has_conflicting_criteria?: boolean;
    missing_required_domains?: string[];
    criteria_verified_by?: string | null;
    criteria_verified_at?: string | null;
  };
  burden: BurdenBreakdown;
  source_filename?: string;
  extracted_page_count?: number;
  extraction_status?:
    | 'extracted'
    | 'gemini_structured'
    | 'partial_extraction'
    | 'ocr_required'
    | 'extraction_failed'
    | 'human_verified'
    | 'synthetic_demo'
    | 'heuristic_fallback'
    | string;
  extraction_notes?: string;
  persistence_status?: 'persisted' | 'session_only_template' | string | null;
  persisted_to_db?: boolean | null;
  amendment_history?: AmendmentHistoryRecord[];
}

export interface FunnelStage {
  stage: string;
  count: number;
  pass_rate: number;
}

export interface SensitivityOpportunity {
  parameter: string;
  current_rule: string;
  proposed_relaxation: string;
  additional_candidates: number;
  relative_gain_percent: number;
}

export interface FunnelSimulationResult {
  total_population: number;
  final_eligible_count: number;
  overall_yield_percentage: number;
  screen_failure_rate: number;
  funnel_stages: FunnelStage[];
  sensitivity_opportunities: SensitivityOpportunity[];
}

export interface RetentionPoint {
  week: number;
  active_patients: number;
  retained_percentage: number;
  cumulative_dropouts: number;
  weekly_dropout_hazard: number;
  is_peak_burden_week: boolean;
}

export interface BenchmarkTrial {
  nct_id: string;
  title: string;
  phase: string;
  actual_status: 'COMPLETED' | 'TERMINATED';
  termination_reason?: string | null;
  enrolled_patients: number;
  enrollment_type?: string | null;
  target_enrollment?: number | null;
  burden_tier?: string | null;
  predicted_pbi?: number | null;
  termination_risk_predicted: string;
  protocol_complexity_flags: string[];
}

export interface HistoricalBenchmarksResponse {
  data_source?: string;
  data_disclaimer?: string;
  benchmark_count?: number;
  trials: BenchmarkTrial[];
}

export interface LiveClinicalTrialSummary {
  data_source?: string;
  nct_id: string;
  brief_title?: string | null;
  status?: string | null;
  conditions?: string[];
  eligibility_criteria_text?: string | null;
}
