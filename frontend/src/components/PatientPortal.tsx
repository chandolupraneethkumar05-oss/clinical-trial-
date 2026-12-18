import { useState, useEffect, useRef } from 'react';
import type { FC } from 'react';
import type { AuthUser } from '../types/auth';
import { UserMenu } from './UserMenu';
import {
  apiFetchJson,
  apiUrl,
  extractApiErrorMessage,
  parseJsonSafe,
  SessionExpiredError,
} from '../lib/api';
import {
  HeartHandshake,
  CheckCircle2,
  AlertCircle,
  ArrowRight,
  Sparkles,
  Sliders,
  RefreshCw,
  ArrowLeft,
  XCircle,
  FileCheck2,
  HelpCircle,
  ChevronDown,
  ChevronUp,
  ShieldAlert,
} from 'lucide-react';

interface PatientPortalProps {
  user: AuthUser;
  onSignOut: () => void;
  onSwitchPersona: () => void;
  onOpenAuth: () => void;
  onReplayTour?: () => void;
  onSessionExpired?: () => void;
  onBackToLanding?: () => void;
}

export interface CriterionCheck {
  criterion: string;
  category: string;
  status?: 'PASS' | 'FAIL' | 'UNKNOWN' | 'NEEDS_INVESTIGATOR_REVIEW';
  evaluation_state?: 'ELIGIBLE' | 'INELIGIBLE' | 'NEEDS_REVIEW' | 'INSUFFICIENT_INFORMATION' | string;
  passed: boolean;
  patient_value: string;
  required_threshold: string;
  impact_note: string;
  is_hard_rule?: boolean;
  is_mandatory?: boolean;
  source_type?: string;
  source_page?: number | null;
  source_text?: string | null;
  review_status?: string;
  conflict_details?: string | null;
}

export interface TrialMatch {
  protocol_id: string;
  title: string;
  indication: string;
  phase: string;
  match_status:
    | 'INVESTIGATOR_VERIFIED_ELIGIBLE'
    | 'PRELIMINARY_MATCH'
    | 'REQUIRES_REVIEW'
    | 'NOT_ELIGIBLE'
    | 'POTENTIALLY_ELIGIBLE'
    | 'ELIGIBLE'
    | 'BORDERLINE'
    | 'INELIGIBLE';
  match_status_label?: string;
  evaluation_state?: 'ELIGIBLE' | 'INELIGIBLE' | 'NEEDS_REVIEW' | 'INSUFFICIENT_INFORMATION' | string;
  eligibility_classification?: string;
  protocol_source_type?: 'SYNTHETIC_DEMO' | 'UPLOADED_PROTOCOL' | string;
  is_investigator_verified?: boolean;
  match_score_pct: number | null;
  passed_criteria_count: number;
  total_criteria_count: number;
  has_unverified_protocol_criteria?: boolean;
  has_conflicting_protocol_criteria?: boolean;
  protocol_review_warnings?: string[];
  match_explanation?: string;
  criteria_breakdown: CriterionCheck[];
  recruitment_acceleration_opportunity?: string;
  patient_burden_summary: {
    pbi_score: number | null;
    attrition_risk_tier: string;
    total_study_visits: number;
    study_duration_weeks?: number | null;
    total_clinic_hours: number | null;
    travel_distance_miles: number | null;
    telehealth_eligible_visits: number;
  };
  investigator_confirmation_required?: boolean;
  investigator_disclaimer?: string;
}

export interface StoredScreeningRecord {
  screening_id: string;
  patient_id: string;
  data_provenance: string;
  is_synthetic_data: boolean;
  investigator_verified: boolean;
  verified_by?: string | null;
  verified_by_role?: string | null;
  verified_at?: string | null;
  verification_notes?: string | null;
  created_at: string;
  matches: TrialMatch[];
}

export interface ClinicalProfile {
  age: number | null;
  primary_cancer_type: string | null;
  cancer_stage: string | null;
  ecog_score: number | null;
  egfr_ml_min: number | null;
  distance_to_center_miles: number | null;
  has_active_brain_mets: boolean | null;
  has_stable_brain_mets: boolean | null;
  has_active_autoimmune: boolean | null;
  has_egfr_sensitizing_mutation: boolean | null;
  has_her2_positive: boolean | null;
  has_hormone_receptor_positive: boolean | null;
  has_bcma_positive: boolean | null;
  anc: number | null;
  platelets: number | null;
  hemoglobin: number | null;
  total_bilirubin: number | null;
  alt_u_l: number | null;
  prior_lines: number | null;
  pdl1_tps_percent: number | null;
}

const EMPTY_CLINICAL_PROFILE: ClinicalProfile = {
  age: null,
  primary_cancer_type: null,
  cancer_stage: null,
  ecog_score: null,
  egfr_ml_min: null,
  distance_to_center_miles: null,
  has_active_brain_mets: null,
  has_stable_brain_mets: null,
  has_active_autoimmune: null,
  has_egfr_sensitizing_mutation: null,
  has_her2_positive: null,
  has_hormone_receptor_positive: null,
  has_bcma_positive: null,
  anc: null,
  platelets: null,
  hemoglobin: null,
  total_bilirubin: null,
  alt_u_l: null,
  prior_lines: null,
  pdl1_tps_percent: null,
};

const SYNTHETIC_DEMO_PROFILE: ClinicalProfile = {
  age: 62,
  primary_cancer_type: 'NSCLC - Adenocarcinoma',
  cancer_stage: 'Stage IV (Oligometastatic)',
  ecog_score: 1,
  egfr_ml_min: 52.0,
  distance_to_center_miles: 24.0,
  has_active_brain_mets: false,
  has_stable_brain_mets: true,
  has_active_autoimmune: false,
  has_egfr_sensitizing_mutation: false,
  has_her2_positive: false,
  has_hormone_receptor_positive: false,
  has_bcma_positive: false,
  anc: 1850.0,
  platelets: 165.0,
  hemoglobin: 11.4,
  total_bilirubin: 1.1,
  alt_u_l: 32.0,
  prior_lines: 0,
  pdl1_tps_percent: 45.0,
};

function parseNullableNumber(raw: string): number | null {
  if (raw.trim() === '') return null;
  const parsed = Number(raw);
  return Number.isFinite(parsed) ? parsed : Number.NaN;
}

function triStateToSelectValue(val: boolean | null): '' | 'true' | 'false' {
  if (val === true) return 'true';
  if (val === false) return 'false';
  return '';
}

function selectValueToTriState(raw: string): boolean | null {
  if (raw === 'true') return true;
  if (raw === 'false') return false;
  return null;
}

function formatProvenanceBadge(provenance: string | null): {
  label: string;
  description: string;
  badgeClass: string;
  isUnverified: boolean;
} {
  switch (provenance) {
    case 'investigator_verified':
      return {
        label: 'Investigator-Verified Clinical Record',
        description: 'Submitted through an authorized clinical investigator workflow.',
        badgeClass: 'bg-sage-100 text-sage-800 border-sage-300',
        isUnverified: false,
      };
    case 'synthetic_demo':
      return {
        label: 'Synthetic Demo Profile — Not Real Clinical Data',
        description: 'Pre-populated demonstration values for simulator walkthroughs only.',
        badgeClass: 'bg-amber-100 text-amber-900 border-amber-300',
        isUnverified: true,
      };
    case 'patient_reported':
      return {
        label: 'Patient-Reported (Unverified by Investigator)',
        description: 'Self-reported parameters have not been clinically verified against medical records.',
        badgeClass: 'bg-blue-100 text-blue-900 border-blue-300',
        isUnverified: true,
      };
    default:
      return {
        label: 'Unknown Provenance (Unverified)',
        description: 'Clinical provenance could not be verified.',
        badgeClass: 'bg-linen-200 text-charcoal-800 border-linen-300',
        isUnverified: true,
      };
  }
}

export const PatientPortal: FC<PatientPortalProps> = ({
  user,
  onSignOut,
  onSwitchPersona,
  onOpenAuth,
  onReplayTour,
  onSessionExpired,
  onBackToLanding,
}) => {
  // Clinical Profile state - initialized without invented clinical values
  const [profile, setProfile] = useState<ClinicalProfile>(EMPTY_CLINICAL_PROFILE);
  const [isDemoMode, setIsDemoMode] = useState<boolean>(false);
  const [showAdvancedLabs, setShowAdvancedLabs] = useState<boolean>(false);

  // Screening Execution & Error State
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [screeningError, setScreeningError] = useState<string | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [matches, setMatches] = useState<TrialMatch[] | null>(null);
  const [summary, setSummary] = useState<string>('');
  const [responseProvenance, setResponseProvenance] = useState<string | null>(null);
  const [screeningMeta, setScreeningMeta] = useState<{
    screening_id?: string;
    verified_by?: string | null;
    verified_by_role?: string | null;
    verified_at?: string | null;
    verification_notes?: string | null;
  } | null>(null);
  const [savedScreenings, setSavedScreenings] = useState<StoredScreeningRecord[]>([]);
  const [isResultStale, setIsResultStale] = useState<boolean>(false);

  // Interest registration state
  const [enrolledTrialIds, setEnrolledTrialIds] = useState<Set<string>>(new Set());
  const [submittingInterestId, setSubmittingInterestId] = useState<string | null>(null);
  const [interestError, setInterestError] = useState<string | null>(null);

  const abortControllerRef = useRef<AbortController | null>(null);
  const isMountedRef = useRef<boolean>(true);

  const updateProfile = (updater: (prev: ClinicalProfile) => ClinicalProfile) => {
    setProfile(updater);
    setValidationError(null);
    if (matches !== null) {
      setIsResultStale(true);
    }
  };

  // Fetch persisted interests and screening verification history on mount
  useEffect(() => {
    isMountedRef.current = true;
    const controller = new AbortController();

    async function loadPatientRecords() {
      if (!user.token) return;
      try {
        const data = await apiFetchJson<Array<{ protocol_id: string }>>('/api/v1/patient/interests', {
          headers: { Authorization: `Bearer ${user.token}` },
          signal: controller.signal,
          onUnauthorized: onSessionExpired,
        });
        if (isMountedRef.current && Array.isArray(data)) {
          setEnrolledTrialIds(new Set(data.map((d) => d.protocol_id)));
        }
      } catch (e) {
        if (e instanceof Error && (e.name === 'AbortError' || e instanceof SessionExpiredError)) return;
        if (isMountedRef.current) {
          setInterestError('Unable to load previously registered study interests.');
        }
      }

      try {
        const screeningsRes = await fetch(apiUrl('/api/v1/patient/screenings'), {
          headers: { Authorization: `Bearer ${user.token}` },
          signal: controller.signal,
        });
        if (screeningsRes.status === 401) {
          onSessionExpired?.();
          return;
        }
        if (screeningsRes.ok) {
          const parsed = (await parseJsonSafe(screeningsRes)) as StoredScreeningRecord[] | null;
          if (isMountedRef.current && Array.isArray(parsed)) {
            setSavedScreenings(parsed);
          }
        }
      } catch (e) {
        if (e instanceof Error && e.name === 'AbortError') return;
      }
    }
    loadPatientRecords();

    return () => {
      isMountedRef.current = false;
      controller.abort();
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
      }
    };
  }, [user.token, onSessionExpired]);

  // Express interest in study
  const handleExpressInterest = async (protocolId: string) => {
    if (submittingInterestId) return;
    setInterestError(null);
    setSubmittingInterestId(protocolId);
    try {
      const headers: Record<string, string> = { 'Content-Type': 'application/json' };
      if (user.token) {
        headers['Authorization'] = `Bearer ${user.token}`;
      }
      await apiFetchJson('/api/v1/patient/interest', {
        method: 'POST',
        headers,
        body: JSON.stringify({ protocol_id: protocolId }),
        onUnauthorized: onSessionExpired,
      });
      if (isMountedRef.current) {
        setEnrolledTrialIds((prev) => new Set([...prev, protocolId]));
      }
    } catch (err) {
      if (err instanceof SessionExpiredError) return;
      if (isMountedRef.current) {
        setInterestError(
          err instanceof Error ? err.message : 'Unable to register interest right now. Please try again.'
        );
      }
    } finally {
      if (isMountedRef.current) {
        setSubmittingInterestId(null);
      }
    }
  };

  // Switch between blank clinical profile and synthetic demo profile
  const handleToggleDemoMode = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    setIsLoading(false);
    setMatches(null);
    setSummary('');
    setResponseProvenance(null);
    setScreeningMeta(null);
    setIsResultStale(false);
    setValidationError(null);
    setScreeningError(null);
    setInterestError(null);

    if (isDemoMode) {
      setIsDemoMode(false);
      setProfile(EMPTY_CLINICAL_PROFILE);
    } else {
      setIsDemoMode(true);
      setProfile(SYNTHETIC_DEMO_PROFILE);
    }
  };

  const handleResetProfile = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    setIsLoading(false);
    setProfile(EMPTY_CLINICAL_PROFILE);
    setIsDemoMode(false);
    setMatches(null);
    setSummary('');
    setResponseProvenance(null);
    setScreeningMeta(null);
    setIsResultStale(false);
    setValidationError(null);
    setScreeningError(null);
    setInterestError(null);
  };

  // Validate numeric fields cleanly before sending
  const validateProfileInputs = (): string[] => {
    const errors: string[] = [];

    if (profile.age === null) {
      errors.push('Age (0–120 years) is required');
    } else if (!Number.isFinite(profile.age) || !Number.isInteger(profile.age) || profile.age < 0 || profile.age > 120) {
      errors.push('Age must be a whole number between 0 and 120');
    }

    if (!profile.cancer_stage || !profile.cancer_stage.trim()) {
      errors.push('Cancer Stage is required');
    }

    if (profile.ecog_score === null) {
      errors.push('ECOG Performance Status (0–4) is required');
    } else if (!Number.isInteger(profile.ecog_score) || profile.ecog_score < 0 || profile.ecog_score > 4) {
      errors.push('ECOG Performance Status must be between 0 and 4');
    }

    if (profile.egfr_ml_min === null) {
      errors.push('Kidney Function (eGFR) is required');
    } else if (!Number.isFinite(profile.egfr_ml_min) || profile.egfr_ml_min < 10 || profile.egfr_ml_min > 150) {
      errors.push('Kidney eGFR must be between 10 and 150 mL/min');
    }

    // Optional numeric fields (validated only if provided)
    if (profile.distance_to_center_miles !== null && (!Number.isFinite(profile.distance_to_center_miles) || profile.distance_to_center_miles < 1 || profile.distance_to_center_miles > 500)) {
      errors.push('Distance to Hospital must be between 1 and 500 miles');
    }
    if (profile.anc !== null && (!Number.isFinite(profile.anc) || profile.anc < 100 || profile.anc > 100000)) {
      errors.push('ANC must be between 100 and 100,000 cells/µL');
    }
    if (profile.platelets !== null && (!Number.isFinite(profile.platelets) || profile.platelets < 10 || profile.platelets > 5000)) {
      errors.push('Platelets must be between 10 and 5,000 x10³/µL');
    }
    if (profile.hemoglobin !== null && (!Number.isFinite(profile.hemoglobin) || profile.hemoglobin < 5 || profile.hemoglobin > 25)) {
      errors.push('Hemoglobin must be between 5 and 25 g/dL');
    }
    if (profile.total_bilirubin !== null && (!Number.isFinite(profile.total_bilirubin) || profile.total_bilirubin < 0.1 || profile.total_bilirubin > 20)) {
      errors.push('Total Bilirubin must be between 0.1 and 20 mg/dL');
    }
    if (profile.alt_u_l !== null && (!Number.isFinite(profile.alt_u_l) || profile.alt_u_l < 5 || profile.alt_u_l > 2000)) {
      errors.push('ALT must be between 5 and 2,000 U/L');
    }
    if (profile.prior_lines !== null && (!Number.isFinite(profile.prior_lines) || !Number.isInteger(profile.prior_lines) || profile.prior_lines < 0 || profile.prior_lines > 10)) {
      errors.push('Prior lines of therapy must be a whole number between 0 and 10');
    }
    if (profile.pdl1_tps_percent !== null && (!Number.isFinite(profile.pdl1_tps_percent) || profile.pdl1_tps_percent < 0 || profile.pdl1_tps_percent > 100)) {
      errors.push('PD-L1 TPS must be between 0% and 100%');
    }

    return errors;
  };

  // Perform Clinical Eligibility Screening
  const handleRunScreening = async () => {
    setValidationError(null);
    setScreeningError(null);
    setInterestError(null);

    const validationErrors = validateProfileInputs();
    if (validationErrors.length > 0) {
      setValidationError(`Please fix the following clinical inputs before screening: ${validationErrors.join('; ')}.`);
      return;
    }

    // Cancel any previous in-flight request to prevent race conditions
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
    const controller = new AbortController();
    abortControllerRef.current = controller;

    // Reset stale results state prior to new request
    setIsLoading(true);
    setMatches(null);
    setSummary('');
    setResponseProvenance(null);
    setIsResultStale(false);

    try {
      const headers: Record<string, string> = { 'Content-Type': 'application/json' };
      if (user.token) {
        headers['Authorization'] = `Bearer ${user.token}`;
      }

      // Build payload containing ONLY explicitly provided values (missing values remain null/omitted)
      // Never assert 'verified_clinical' from the frontend portal.
      const payload: Record<string, unknown> = {
        patient_id: user.id || 'PT-VOLUNTEER',
        is_demo_profile: isDemoMode,
        data_provenance: isDemoMode ? 'synthetic_demo' : 'patient_reported',
        age: profile.age,
        cancer_stage: profile.cancer_stage,
        ecog_score: profile.ecog_score,
        egfr_ml_min: profile.egfr_ml_min,
      };

      if (profile.primary_cancer_type !== null) payload.primary_cancer_type = profile.primary_cancer_type;
      if (profile.distance_to_center_miles !== null) payload.distance_to_center_miles = profile.distance_to_center_miles;
      if (profile.has_active_brain_mets !== null) payload.has_active_brain_mets = profile.has_active_brain_mets;
      if (profile.has_stable_brain_mets !== null) payload.has_stable_brain_mets = profile.has_stable_brain_mets;
      if (profile.has_active_autoimmune !== null) payload.has_active_autoimmune = profile.has_active_autoimmune;
      if (profile.has_egfr_sensitizing_mutation !== null) {
        payload.has_egfr_sensitizing_mutation = profile.has_egfr_sensitizing_mutation;
      }
      if (profile.has_her2_positive !== null) payload.has_her2_positive = profile.has_her2_positive;
      if (profile.has_hormone_receptor_positive !== null) {
        payload.has_hormone_receptor_positive = profile.has_hormone_receptor_positive;
      }
      if (profile.has_bcma_positive !== null) payload.has_bcma_positive = profile.has_bcma_positive;
      if (profile.anc !== null) payload.anc = profile.anc;
      if (profile.platelets !== null) payload.platelets = profile.platelets;
      if (profile.hemoglobin !== null) payload.hemoglobin = profile.hemoglobin;
      if (profile.total_bilirubin !== null) payload.total_bilirubin = profile.total_bilirubin;
      if (profile.alt_u_l !== null) payload.alt_u_l = profile.alt_u_l;
      if (profile.prior_lines !== null) payload.prior_lines = profile.prior_lines;
      if (profile.pdl1_tps_percent !== null) payload.pdl1_tps_percent = profile.pdl1_tps_percent;

      const res = await fetch(apiUrl('/api/v1/patient/screen-eligibility'), {
        method: 'POST',
        headers,
        body: JSON.stringify(payload),
        signal: controller.signal,
      });

      if (controller.signal.aborted || !isMountedRef.current || abortControllerRef.current !== controller) {
        return;
      }

      if (res.status === 401) {
        onSessionExpired?.();
        throw new SessionExpiredError();
      }

      const rawData = await parseJsonSafe(res);
      if (controller.signal.aborted || !isMountedRef.current || abortControllerRef.current !== controller) {
        return;
      }

      if (!res.ok) {
        throw new Error(extractApiErrorMessage(rawData, `Screening service returned HTTP ${res.status}.`));
      }

      const data = rawData as {
        screening_id?: string;
        matches?: TrialMatch[];
        recruitment_support_summary?: string;
        data_provenance?: string;
        verified_by?: string | null;
        verified_by_role?: string | null;
        verified_at?: string | null;
        verification_notes?: string | null;
        is_synthetic_data?: boolean;
        evaluation_timestamp?: string;
      } | null;

      if (!data || !Array.isArray(data.matches)) {
        throw new Error('Received an unexpected response structure from the screening engine.');
      }

      const resolvedProv = data.data_provenance || (isDemoMode ? 'synthetic_demo' : 'patient_reported');
      setMatches(data.matches);
      setSummary(data.recruitment_support_summary || '');
      setResponseProvenance(resolvedProv);
      setScreeningMeta({
        screening_id: data.screening_id,
        verified_by: data.verified_by ?? null,
        verified_by_role: data.verified_by_role ?? null,
        verified_at: data.verified_at ?? null,
        verification_notes: data.verification_notes ?? null,
      });
      if (data.screening_id) {
        setSavedScreenings((prev) => [
          {
            screening_id: data.screening_id!,
            patient_id: user.id,
            data_provenance: resolvedProv,
            is_synthetic_data: Boolean(data.is_synthetic_data ?? isDemoMode),
            investigator_verified: resolvedProv === 'investigator_verified',
            verified_by: data.verified_by ?? null,
            verified_by_role: data.verified_by_role ?? null,
            verified_at: data.verified_at ?? null,
            verification_notes: data.verification_notes ?? null,
            created_at: data.evaluation_timestamp || new Date().toISOString(),
            matches: data.matches!,
          },
          ...prev.filter((s) => s.screening_id !== data.screening_id).slice(0, 9),
        ]);
      }
      setIsResultStale(false);
    } catch (err: unknown) {
      if (err instanceof Error && err.name === 'AbortError') {
        return;
      }
      if (!isMountedRef.current || abortControllerRef.current !== controller) {
        return;
      }
      if (err instanceof SessionExpiredError) {
        return;
      }
      setMatches(null);
      setResponseProvenance(null);
      setScreeningMeta(null);
      setScreeningError(
        err instanceof Error ? err.message : 'Unable to complete protocol screening. Please verify your connection.'
      );
    } finally {
      if (isMountedRef.current && abortControllerRef.current === controller) {
        setIsLoading(false);
      }
    }
  };

  const missingOptionalFields: string[] = [];
  if (profile.has_active_brain_mets === null || profile.has_stable_brain_mets === null) {
    missingOptionalFields.push('CNS Metastases History');
  }
  if (profile.has_active_autoimmune === null) missingOptionalFields.push('Autoimmune History');
  if (profile.has_egfr_sensitizing_mutation === null) missingOptionalFields.push('EGFR Mutation Status');
  if (profile.anc === null || profile.platelets === null || profile.hemoglobin === null || profile.total_bilirubin === null || profile.alt_u_l === null) {
    missingOptionalFields.push('Laboratory Values');
  }

  const provenanceInfo = responseProvenance ? formatProvenanceBadge(responseProvenance) : null;

  return (
    <div className="min-h-screen bg-linen-100 flex flex-col font-sans text-charcoal-900">
      {/* ── Slim Top Header ─────────────────────────────────────────────────── */}
      <header className="sticky top-0 z-40 bg-linen-50/95 backdrop-blur-md border-b border-linen-300">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-14 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            {onBackToLanding && (
              <button
                type="button"
                onClick={onBackToLanding}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium text-charcoal-700 bg-white hover:bg-linen-200 border border-linen-300 transition-colors cursor-pointer whitespace-nowrap shrink-0"
              >
                <ArrowLeft className="w-3.5 h-3.5 text-charcoal-500" />
                <span className="hidden sm:inline">Overview</span>
              </button>
            )}
            <div className="h-8 w-8 rounded-lg bg-sky-50 border border-sky-200 flex items-center justify-center shrink-0">
              <HeartHandshake className="h-4 w-4 text-sky-700" />
            </div>
            <div className="flex items-center gap-2 min-w-0">
              <span className="font-serif font-bold text-sm tracking-tight text-charcoal-900 truncate">
                ProtocolShield Patient Portal
              </span>
              <span
                className={`hidden md:inline-flex px-2 py-0.5 rounded-full text-[10px] font-mono font-semibold whitespace-nowrap shrink-0 ${
                  provenanceInfo
                    ? provenanceInfo.badgeClass
                    : 'bg-sky-50 text-sky-800 border border-sky-200'
                }`}
              >
                {provenanceInfo ? provenanceInfo.label : 'Patient-Reported (Unverified)'}
              </span>
              {isDemoMode && (
                <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-amber-100 text-amber-800 border border-amber-300 whitespace-nowrap shrink-0">
                  Demo Profile
                </span>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            <UserMenu
              user={user}
              onOpenAuth={onOpenAuth}
              onSignOut={onSignOut}
              onSwitchPersona={onSwitchPersona}
              onReplayTour={onReplayTour}
            />
          </div>
        </div>
      </header>

      {/* ── Main Portal Body ────────────────────────────────────────────────── */}
      <div className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-5">
        
        {/* Calm Welcome & Privacy Summary Card */}
        <div className="bg-white rounded-2xl border border-linen-300 p-5 shadow-2xs space-y-3">
          <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
            <div className="space-y-1">
              <span className="text-[10px] font-mono uppercase tracking-widest text-sky-700 font-bold block">
                Patient Trial Self-Screening & Burden Evaluator
              </span>
              <h1 className="font-serif text-xl sm:text-2xl text-charcoal-900 font-bold">
                Welcome, {user.name}
              </h1>
              <p className="text-xs text-charcoal-600 max-w-2xl leading-relaxed">
                Enter your clinical details below to check preliminary protocol matches. Unprovided optional labs stay marked unknown for clinician review rather than assumed negative.
              </p>
            </div>

            <button
              type="button"
              data-tour-id="patient-demo-btn"
              onClick={handleToggleDemoMode}
              className={`px-3.5 py-2 rounded-xl text-xs font-semibold font-mono border transition-all cursor-pointer whitespace-nowrap shrink-0 ${
                isDemoMode
                  ? 'bg-amber-100 text-amber-900 border-amber-300 hover:bg-amber-200'
                  : 'bg-linen-100 text-charcoal-800 border-linen-300 hover:bg-linen-200'
              }`}
            >
              {isDemoMode ? 'Clear Demo Patient' : 'Load Demo Patient Profile'}
            </button>
          </div>

          {/* Demo & Safety Notices (Compact Bar) */}
          <div className="pt-2.5 border-t border-linen-200 flex flex-col sm:flex-row gap-2.5 text-[11px]">
            <div className="flex-1 px-3 py-2 rounded-xl bg-sky-50/70 border border-sky-200 text-sky-900 flex items-start gap-2">
              <HelpCircle className="h-3.5 w-3.5 text-sky-700 shrink-0 mt-0.5" />
              <span>
                Self-submitted entries remain patient-reported until verified by a licensed investigator — preliminary simulator only, not medical advice.
              </span>
            </div>
            {isDemoMode && (
              <div className="flex-1 px-3 py-2 rounded-xl bg-amber-50 border border-amber-300 text-amber-900 flex items-start gap-2">
                <AlertCircle className="h-3.5 w-3.5 text-amber-700 shrink-0 mt-0.5" />
                <div>
                  <span className="font-semibold text-amber-950 block">
                    Synthetic Demo Patient Profile Active — Not Real Clinical Data
                  </span>
                  <span>
                    Age 62, Stage IV, eGFR 52 — demonstration profile only, not real clinical data.
                  </span>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Two-Column Grid: Left Controls / Right Matches */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
          
          {/* Left Column: Patient Profile Form */}
          <div className="lg:col-span-4 space-y-6">
            <div data-tour-id="patient-form" className="bg-white rounded-3xl border border-linen-300 p-6 shadow-xs space-y-5">
              <div className="flex items-center justify-between pb-3 border-b border-linen-200">
                <div className="flex items-center space-x-2">
                  <Sliders className="h-4 w-4 text-blue-600" />
                  <h3 className="font-serif font-bold text-sm text-charcoal-900">
                    Clinical Parameters
                  </h3>
                </div>
                {(profile.age !== null || profile.cancer_stage !== null || profile.ecog_score !== null || profile.egfr_ml_min !== null) && (
                  <button
                    type="button"
                    onClick={handleResetProfile}
                    className="text-[10px] font-mono text-charcoal-400 hover:text-charcoal-700 underline cursor-pointer"
                  >
                    Reset Form
                  </button>
                )}
              </div>

              {/* Validation Warning */}
              {validationError && (
                <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 flex items-start space-x-2">
                  <XCircle className="h-4 w-4 text-red-500 shrink-0 mt-0.5" />
                  <span className="leading-snug">{validationError}</span>
                </div>
              )}

              {/* Age Input */}
              <div className="space-y-1">
                <div className="flex items-center justify-between text-xs">
                  <label htmlFor="patient-age" className="text-charcoal-700 font-medium">Age (Years) *</label>
                  <span className="font-mono font-bold text-charcoal-900">
                    {profile.age !== null && Number.isFinite(profile.age) ? `${profile.age} years` : 'Required'}
                  </span>
                </div>
                <input
                  id="patient-age"
                  type="number"
                  min="0"
                  max="120"
                  placeholder="e.g. 58"
                  value={profile.age !== null && Number.isFinite(profile.age) ? profile.age : ''}
                  onChange={(e) => {
                    const val = parseNullableNumber(e.target.value);
                    updateProfile((p) => ({ ...p, age: val }));
                  }}
                  className="w-full p-2 text-xs bg-linen-50 border border-linen-300 rounded-xl focus:outline-none focus:border-blue-500 font-mono"
                />
              </div>

              {/* Primary Diagnosis (Optional) */}
              <div className="space-y-1">
                <label htmlFor="patient-diagnosis" className="text-xs font-medium text-charcoal-700 block">
                  Primary Diagnosis (Optional)
                </label>
                <select
                  id="patient-diagnosis"
                  value={profile.primary_cancer_type ?? ''}
                  onChange={(e) => {
                    const val = e.target.value === '' ? null : e.target.value;
                    updateProfile((p) => ({ ...p, primary_cancer_type: val }));
                  }}
                  className="w-full p-2 text-xs bg-linen-50 border border-linen-300 rounded-xl focus:outline-none focus:border-blue-500 font-mono"
                >
                  <option value="">Not Specified (Screen Across Portfolio)</option>
                  <option value="NSCLC - Adenocarcinoma">NSCLC — Adenocarcinoma</option>
                  <option value="NSCLC - Squamous Cell">NSCLC — Squamous Cell</option>
                  <option value="Breast Cancer - Triple Negative (TNBC)">Triple-Negative Breast Cancer (TNBC)</option>
                  <option value="Breast Cancer - HR+/HER2-">Breast Cancer (HR+ / HER2-)</option>
                  <option value="Multiple Myeloma - IgG">Multiple Myeloma</option>
                </select>
              </div>

              {/* Cancer Stage */}
              <div className="space-y-1">
                <label htmlFor="patient-stage" className="text-xs font-medium text-charcoal-700 block">
                  Cancer Stage *
                </label>
                <select
                  id="patient-stage"
                  value={profile.cancer_stage ?? ''}
                  onChange={(e) => {
                    const val = e.target.value === '' ? null : e.target.value;
                    updateProfile((p) => ({ ...p, cancer_stage: val }));
                  }}
                  className="w-full p-2 text-xs bg-linen-50 border border-linen-300 rounded-xl focus:outline-none focus:border-blue-500 font-mono"
                >
                  <option value="">Select cancer stage…</option>
                  <option value="Stage IV (Oligometastatic)">Stage IV (Oligometastatic)</option>
                  <option value="Stage IV (Polymetastatic)">Stage IV (Polymetastatic)</option>
                  <option value="Stage IIIB">Stage IIIB (Locally Advanced)</option>
                  <option value="Stage IIIC">Stage IIIC (Locally Advanced)</option>
                  <option value="Stage II">Stage II (Early / Resectable)</option>
                  <option value="Stage I (ISS)">Stage I (ISS — Myeloma)</option>
                  <option value="Stage II (ISS)">Stage II (ISS — Myeloma)</option>
                  <option value="Stage III (ISS)">Stage III (ISS — Myeloma)</option>
                </select>
              </div>

              {/* Renal eGFR Input */}
              <div className="space-y-1">
                <div className="flex items-center justify-between text-xs">
                  <label htmlFor="patient-egfr" className="text-charcoal-700 font-medium">Kidney eGFR (mL/min) *</label>
                  <span className={`font-mono font-bold ${
                    profile.egfr_ml_min === null || !Number.isFinite(profile.egfr_ml_min) ? 'text-charcoal-400' :
                    profile.egfr_ml_min >= 60 ? 'text-sage-700' :
                    profile.egfr_ml_min >= 50 ? 'text-amber-600' : 'text-red-600'
                  }`}>
                    {profile.egfr_ml_min !== null && Number.isFinite(profile.egfr_ml_min)
                      ? `${profile.egfr_ml_min} mL/min`
                      : 'Required'}
                  </span>
                </div>
                <input
                  id="patient-egfr"
                  type="number"
                  min="10"
                  max="150"
                  step="1"
                  placeholder="e.g. 65"
                  value={profile.egfr_ml_min !== null && Number.isFinite(profile.egfr_ml_min) ? profile.egfr_ml_min : ''}
                  onChange={(e) => {
                    const val = parseNullableNumber(e.target.value);
                    updateProfile((p) => ({ ...p, egfr_ml_min: val }));
                  }}
                  className="w-full p-2 text-xs bg-linen-50 border border-linen-300 rounded-xl focus:outline-none focus:border-blue-500 font-mono"
                />
                <span className="text-[10px] text-charcoal-500 font-mono block">
                  {profile.egfr_ml_min !== null && Number.isFinite(profile.egfr_ml_min) && profile.egfr_ml_min < 60 && profile.egfr_ml_min >= 50
                    ? 'Borderline clearance (50–59 mL/min).'
                    : profile.egfr_ml_min !== null && Number.isFinite(profile.egfr_ml_min) && profile.egfr_ml_min >= 60
                    ? 'Standard renal clearance threshold met.'
                    : profile.egfr_ml_min !== null && Number.isFinite(profile.egfr_ml_min)
                    ? 'Low renal clearance (< 50 mL/min).'
                    : 'Standard trials typically require eGFR ≥ 50 or 60 mL/min.'}
                </span>
              </div>

              {/* ECOG Score */}
              <div className="space-y-1">
                <label className="text-xs font-medium text-charcoal-700 block">
                  ECOG Performance Status *
                </label>
                <div className="grid grid-cols-3 gap-2 text-center text-xs">
                  {[0, 1, 2].map((s) => (
                    <button
                      key={s}
                      type="button"
                      onClick={() => updateProfile((p) => ({ ...p, ecog_score: s }))}
                      className={`p-2 rounded-xl border transition-all cursor-pointer ${
                        profile.ecog_score === s
                          ? 'bg-blue-600 text-white border-blue-600 font-semibold'
                          : 'bg-linen-50 text-charcoal-700 border-linen-200 hover:bg-linen-100'
                      }`}
                    >
                      <span className="font-mono text-xs block">ECOG {s}</span>
                      <span className="text-[9px] block opacity-80">
                        {s === 0 ? 'Fully active' : s === 1 ? 'Mild fatigue' : 'Ambulatory'}
                      </span>
                    </button>
                  ))}
                </div>
              </div>

              {/* Distance to Hospital */}
              <div className="space-y-1">
                <div className="flex items-center justify-between text-xs">
                  <label htmlFor="patient-distance" className="text-charcoal-700 font-medium">Distance to Hospital</label>
                  <span className="font-mono font-bold text-charcoal-900">
                    {profile.distance_to_center_miles !== null && Number.isFinite(profile.distance_to_center_miles)
                      ? `${profile.distance_to_center_miles} mi`
                      : 'Optional'}
                  </span>
                </div>
                <input
                  id="patient-distance"
                  type="number"
                  min="1"
                  max="500"
                  placeholder="Optional (e.g. 25)"
                  value={profile.distance_to_center_miles !== null && Number.isFinite(profile.distance_to_center_miles) ? profile.distance_to_center_miles : ''}
                  onChange={(e) => {
                    const val = parseNullableNumber(e.target.value);
                    updateProfile((p) => ({ ...p, distance_to_center_miles: val }));
                  }}
                  className="w-full p-2 text-xs bg-linen-50 border border-linen-300 rounded-xl focus:outline-none focus:border-blue-500 font-mono"
                />
              </div>

              {/* CNS Metastases (3-state explicit selection — never defaults missing to false) */}
              <div className="space-y-2.5 pt-2 border-t border-linen-200">
                <span className="text-[11px] font-semibold text-charcoal-800 block">
                  CNS & Safety History (Leave "Not Provided" if Unknown)
                </span>

                <div className="space-y-1">
                  <label htmlFor="active-cns-select" className="text-[11px] text-charcoal-700 block">
                    Untreated / Active Brain Metastases
                  </label>
                  <select
                    id="active-cns-select"
                    value={triStateToSelectValue(profile.has_active_brain_mets)}
                    onChange={(e) =>
                      updateProfile((p) => ({ ...p, has_active_brain_mets: selectValueToTriState(e.target.value) }))
                    }
                    className="w-full p-1.5 text-xs bg-linen-50 border border-linen-300 rounded-xl font-mono"
                  >
                    <option value="">Unknown / Not Provided</option>
                    <option value="false">No — Confirmed No Active Brain Mets</option>
                    <option value="true">Yes — Active / Untreated Brain Mets</option>
                  </select>
                </div>

                <div className="space-y-1">
                  <label htmlFor="stable-cns-select" className="text-[11px] text-charcoal-700 block">
                    Treated & Stable Brain Metastases
                  </label>
                  <select
                    id="stable-cns-select"
                    value={triStateToSelectValue(profile.has_stable_brain_mets)}
                    onChange={(e) =>
                      updateProfile((p) => ({ ...p, has_stable_brain_mets: selectValueToTriState(e.target.value) }))
                    }
                    className="w-full p-1.5 text-xs bg-linen-50 border border-linen-300 rounded-xl font-mono"
                  >
                    <option value="">Unknown / Not Provided</option>
                    <option value="false">No — Confirmed No Stable Brain Mets</option>
                    <option value="true">Yes — Treated & Radiographically Stable</option>
                  </select>
                </div>

                <div className="space-y-1">
                  <label htmlFor="autoimmune-select" className="text-[11px] text-charcoal-700 block">
                    Active Autoimmune Disease
                  </label>
                  <select
                    id="autoimmune-select"
                    value={triStateToSelectValue(profile.has_active_autoimmune)}
                    onChange={(e) =>
                      updateProfile((p) => ({ ...p, has_active_autoimmune: selectValueToTriState(e.target.value) }))
                    }
                    className="w-full p-1.5 text-xs bg-linen-50 border border-linen-300 rounded-xl font-mono"
                  >
                    <option value="">Unknown / Not Provided</option>
                    <option value="false">No — Confirmed No Active Autoimmune</option>
                    <option value="true">Yes — Active Autoimmune Disease</option>
                  </select>
                </div>

                <div className="space-y-1">
                  <label htmlFor="egfr-mut-select" className="text-[11px] text-charcoal-700 block">
                    EGFR Sensitizing Mutation (Ex19del / L858R)
                  </label>
                  <select
                    id="egfr-mut-select"
                    value={triStateToSelectValue(profile.has_egfr_sensitizing_mutation)}
                    onChange={(e) =>
                      updateProfile((p) => ({
                        ...p,
                        has_egfr_sensitizing_mutation: selectValueToTriState(e.target.value),
                      }))
                    }
                    className="w-full p-1.5 text-xs bg-linen-50 border border-linen-300 rounded-xl font-mono"
                  >
                    <option value="">Unknown / Not Provided</option>
                    <option value="false">No — Confirmed Negative (Wild-Type)</option>
                    <option value="true">Yes — Confirmed EGFR Mutation Positive</option>
                  </select>
                </div>
              </div>

              {/* Advanced Lab Biomarkers Accordion */}
              <div className="pt-2 border-t border-linen-200">
                <button
                  type="button"
                  onClick={() => setShowAdvancedLabs(!showAdvancedLabs)}
                  className="w-full flex items-center justify-between text-xs text-charcoal-600 font-medium hover:text-charcoal-900 cursor-pointer"
                >
                  <span>Additional Clinical Labs & History (Optional)</span>
                  {showAdvancedLabs ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                </button>

                {showAdvancedLabs && (
                  <div className="pt-3 space-y-3">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[10px] text-charcoal-500 block">ANC (cells/µL)</label>
                        <input
                          type="number"
                          placeholder="Not provided"
                          value={profile.anc !== null && Number.isFinite(profile.anc) ? profile.anc : ''}
                          onChange={(e) => updateProfile((p) => ({ ...p, anc: parseNullableNumber(e.target.value) }))}
                          className="w-full p-1.5 text-xs bg-linen-50 border border-linen-300 rounded-lg font-mono"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-charcoal-500 block">Platelets (x10³/µL)</label>
                        <input
                          type="number"
                          placeholder="Not provided"
                          value={profile.platelets !== null && Number.isFinite(profile.platelets) ? profile.platelets : ''}
                          onChange={(e) => updateProfile((p) => ({ ...p, platelets: parseNullableNumber(e.target.value) }))}
                          className="w-full p-1.5 text-xs bg-linen-50 border border-linen-300 rounded-lg font-mono"
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[10px] text-charcoal-500 block">Hemoglobin (g/dL)</label>
                        <input
                          type="number"
                          step="0.1"
                          placeholder="Not provided"
                          value={profile.hemoglobin !== null && Number.isFinite(profile.hemoglobin) ? profile.hemoglobin : ''}
                          onChange={(e) => updateProfile((p) => ({ ...p, hemoglobin: parseNullableNumber(e.target.value) }))}
                          className="w-full p-1.5 text-xs bg-linen-50 border border-linen-300 rounded-lg font-mono"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-charcoal-500 block">Bilirubin (mg/dL)</label>
                        <input
                          type="number"
                          step="0.1"
                          placeholder="Not provided"
                          value={profile.total_bilirubin !== null && Number.isFinite(profile.total_bilirubin) ? profile.total_bilirubin : ''}
                          onChange={(e) => updateProfile((p) => ({ ...p, total_bilirubin: parseNullableNumber(e.target.value) }))}
                          className="w-full p-1.5 text-xs bg-linen-50 border border-linen-300 rounded-lg font-mono"
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-3 gap-2">
                      <div>
                        <label className="text-[10px] text-charcoal-500 block">ALT (U/L)</label>
                        <input
                          type="number"
                          placeholder="Not provided"
                          value={profile.alt_u_l !== null && Number.isFinite(profile.alt_u_l) ? profile.alt_u_l : ''}
                          onChange={(e) => updateProfile((p) => ({ ...p, alt_u_l: parseNullableNumber(e.target.value) }))}
                          className="w-full p-1.5 text-xs bg-linen-50 border border-linen-300 rounded-lg font-mono"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-charcoal-500 block">Prior Lines</label>
                        <input
                          type="number"
                          min="0"
                          max="10"
                          placeholder="Not provided"
                          value={profile.prior_lines !== null && Number.isFinite(profile.prior_lines) ? profile.prior_lines : ''}
                          onChange={(e) => updateProfile((p) => ({ ...p, prior_lines: parseNullableNumber(e.target.value) }))}
                          className="w-full p-1.5 text-xs bg-linen-50 border border-linen-300 rounded-lg font-mono"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-charcoal-500 block">PD-L1 TPS %</label>
                        <input
                          type="number"
                          min="0"
                          max="100"
                          placeholder="Optional"
                          value={profile.pdl1_tps_percent !== null && Number.isFinite(profile.pdl1_tps_percent) ? profile.pdl1_tps_percent : ''}
                          onChange={(e) => updateProfile((p) => ({ ...p, pdl1_tps_percent: parseNullableNumber(e.target.value) }))}
                          className="w-full p-1.5 text-xs bg-linen-50 border border-linen-300 rounded-lg font-mono"
                        />
                      </div>
                    </div>
                    <div className="grid grid-cols-3 gap-2">
                      <div>
                        <label htmlFor="her2-status-select" className="text-[10px] text-charcoal-500 block">
                          HER2 Status
                        </label>
                        <select
                          id="her2-status-select"
                          value={triStateToSelectValue(profile.has_her2_positive)}
                          onChange={(e) =>
                            updateProfile((p) => ({ ...p, has_her2_positive: selectValueToTriState(e.target.value) }))
                          }
                          className="w-full p-1.5 text-[11px] bg-linen-50 border border-linen-300 rounded-lg font-mono"
                        >
                          <option value="">Unknown</option>
                          <option value="false">Negative (-)</option>
                          <option value="true">Positive (+)</option>
                        </select>
                      </div>
                      <div>
                        <label htmlFor="hr-status-select" className="text-[10px] text-charcoal-500 block">
                          ER/PR Receptor
                        </label>
                        <select
                          id="hr-status-select"
                          value={triStateToSelectValue(profile.has_hormone_receptor_positive)}
                          onChange={(e) =>
                            updateProfile((p) => ({
                              ...p,
                              has_hormone_receptor_positive: selectValueToTriState(e.target.value),
                            }))
                          }
                          className="w-full p-1.5 text-[11px] bg-linen-50 border border-linen-300 rounded-lg font-mono"
                        >
                          <option value="">Unknown</option>
                          <option value="false">Negative (-)</option>
                          <option value="true">Positive (+)</option>
                        </select>
                      </div>
                      <div>
                        <label htmlFor="bcma-status-select" className="text-[10px] text-charcoal-500 block">
                          BCMA Marker
                        </label>
                        <select
                          id="bcma-status-select"
                          value={triStateToSelectValue(profile.has_bcma_positive)}
                          onChange={(e) =>
                            updateProfile((p) => ({ ...p, has_bcma_positive: selectValueToTriState(e.target.value) }))
                          }
                          className="w-full p-1.5 text-[11px] bg-linen-50 border border-linen-300 rounded-lg font-mono"
                        >
                          <option value="">Unknown</option>
                          <option value="true">Positive (+)</option>
                          <option value="false">Negative (-)</option>
                        </select>
                      </div>
                    </div>
                  </div>
                )}
              </div>

              {missingOptionalFields.length > 0 && (
                <div className="p-2.5 rounded-xl bg-linen-100 border border-linen-200 text-[10px] text-charcoal-600 font-mono">
                  <strong className="text-charcoal-800">Unprovided optional fields:</strong>{' '}
                  {missingOptionalFields.join(', ')}. These will be evaluated as Unknown / Investigator Review Required.
                </div>
              )}

              {/* Primary Action Button */}
              <button
                type="button"
                data-tour-id="patient-screen-btn"
                onClick={handleRunScreening}
                disabled={isLoading}
                className="w-full py-3 px-4 rounded-xl text-xs font-semibold bg-blue-600 hover:bg-blue-700 text-white shadow-xs transition-colors flex items-center justify-center space-x-2 cursor-pointer disabled:opacity-50"
              >
                {isLoading ? (
                  <>
                    <RefreshCw className="h-4 w-4 animate-spin" />
                    <span>Evaluating Protocol Eligibility…</span>
                  </>
                ) : (
                  <>
                    <FileCheck2 className="h-4 w-4" />
                    <span>Run Eligibility Screening</span>
                  </>
                )}
              </button>

            </div>
          </div>

          {/* Right Column: Trial Match Results Cards */}
          <div data-tour-id="patient-results" className="lg:col-span-8 space-y-6">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div>
                <h2 className="font-serif font-bold text-lg text-charcoal-900">
                  Evaluated Trial Portfolio
                </h2>
                <p className="text-xs text-charcoal-500 font-mono mt-0.5">
                  {summary || 'Complete required clinical parameters on the left to screen trials.'}
                </p>
              </div>
              {provenanceInfo && (
                <span className={`px-3 py-1 rounded-full text-[10px] font-mono font-bold border self-start ${provenanceInfo.badgeClass}`}>
                  {provenanceInfo.label}
                </span>
              )}
            </div>

            {provenanceInfo && provenanceInfo.isUnverified && (
              <div className="p-3 rounded-2xl bg-amber-50/70 border border-amber-200 text-[11px] text-amber-900 flex items-start space-x-2">
                <ShieldAlert className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
                <span>
                  <strong>Data Provenance Notice ({provenanceInfo.label}):</strong> {provenanceInfo.description}{' '}
                  Preliminary matches based on self-reported or demonstration inputs do not confirm clinical trial eligibility or enrollment.
                </span>
              </div>
            )}

            {provenanceInfo && !provenanceInfo.isUnverified && screeningMeta?.verified_by && (
              <div className="p-3 rounded-2xl bg-sage-50 border border-sage-200 text-[11px] text-sage-900 flex items-start space-x-2">
                <CheckCircle2 className="h-4 w-4 text-sage-600 shrink-0 mt-0.5" />
                <span>
                  <strong>Investigator Verification Recorded:</strong> Verified by{' '}
                  <span className="font-semibold">{screeningMeta.verified_by}</span>
                  {screeningMeta.verified_by_role ? ` (${screeningMeta.verified_by_role})` : ''}
                  {screeningMeta.verified_at ? ` at ${screeningMeta.verified_at}` : ''}.
                </span>
              </div>
            )}

            {isResultStale && matches !== null && (
              <div className="p-3 rounded-2xl bg-amber-50 border border-amber-300 text-xs text-amber-900 flex items-center justify-between">
                <span>Clinical parameters were modified after this evaluation. Re-run screening to refresh results.</span>
                <button
                  type="button"
                  onClick={handleRunScreening}
                  className="px-3 py-1 rounded-lg bg-amber-700 text-white text-[11px] font-semibold hover:bg-amber-800 cursor-pointer ml-3 shrink-0"
                >
                  Re-run Now
                </button>
              </div>
            )}

            {interestError && (
              <div className="p-3 rounded-2xl bg-red-50 border border-red-200 text-xs text-red-800 flex items-center justify-between">
                <span>{interestError}</span>
                <button
                  type="button"
                  onClick={() => setInterestError(null)}
                  className="text-red-600 font-semibold ml-3 cursor-pointer"
                >
                  Dismiss
                </button>
              </div>
            )}

            {/* Error Banner */}
            {screeningError && (
              <div className="p-4 rounded-2xl bg-red-50 border border-red-200 text-xs text-red-800 space-y-2">
                <div className="flex items-center space-x-2 font-semibold">
                  <XCircle className="h-4 w-4 text-red-600" />
                  <span>Screening Service Error</span>
                </div>
                <p className="text-red-700">{screeningError}</p>
                <button
                  type="button"
                  onClick={handleRunScreening}
                  className="px-3 py-1 bg-red-600 text-white text-[11px] rounded-lg font-semibold hover:bg-red-700 cursor-pointer"
                >
                  Retry Screening
                </button>
              </div>
            )}

            {/* Loading State */}
            {isLoading && (
              <div className="bg-white rounded-3xl border border-linen-300 p-12 text-center space-y-3 shadow-xs">
                <RefreshCw className="h-7 w-7 text-blue-600 animate-spin mx-auto" />
                <h3 className="font-serif font-bold text-base text-charcoal-900">
                  Evaluating Clinical Phenotype Against Active Protocols
                </h3>
                <p className="text-xs text-charcoal-500 max-w-md mx-auto">
                  Performing deterministic 4-state criterion matching against canonical oncology protocols and uploaded clinical trial documents.
                </p>
              </div>
            )}

            {/* Empty State before screening */}
            {!isLoading && !screeningError && matches === null && (
              <div className="bg-white rounded-3xl border border-linen-300 p-12 text-center space-y-4 shadow-xs">
                <div className="h-12 w-12 rounded-2xl bg-blue-50 border border-blue-200 text-blue-600 flex items-center justify-center mx-auto">
                  <Sliders className="h-6 w-6" />
                </div>
                <div className="space-y-1">
                  <h3 className="font-serif font-bold text-base text-charcoal-900">
                    No Screening Performed Yet
                  </h3>
                  <p className="text-xs text-charcoal-500 max-w-md mx-auto leading-relaxed">
                    Provide patient parameters (Age, Cancer Stage, ECOG score, and Kidney eGFR) on the left panel, or click <strong>"Load Demo Patient Profile"</strong> to evaluate a synthetic scenario.
                  </p>
                </div>
              </div>
            )}

            {/* Evaluated Matches List */}
            {!isLoading && matches !== null && (
              <div className="space-y-5">
                {matches.map((trial) => {
                  const isVerifiedEligible =
                    (trial.match_status === 'INVESTIGATOR_VERIFIED_ELIGIBLE' ||
                      trial.is_investigator_verified === true) &&
                    responseProvenance === 'investigator_verified' &&
                    trial.match_status !== 'REQUIRES_REVIEW' &&
                    trial.match_status !== 'NOT_ELIGIBLE';
                  const isPreliminaryMatch =
                    !isVerifiedEligible &&
                    (trial.match_status === 'PRELIMINARY_MATCH' ||
                      trial.match_status === 'POTENTIALLY_ELIGIBLE' ||
                      trial.match_status === 'ELIGIBLE');
                  const isBorderline =
                    trial.match_status === 'REQUIRES_REVIEW' || trial.match_status === 'BORDERLINE';
                  const isEnrolled = enrolledTrialIds.has(trial.protocol_id);
                  const isSubmittingThis = submittingInterestId === trial.protocol_id;

                  const badgeStyle = isVerifiedEligible
                    ? 'bg-sage-100 text-sage-800 border-sage-300'
                    : isPreliminaryMatch
                    ? responseProvenance === 'synthetic_demo'
                      ? 'bg-amber-100 text-amber-900 border-amber-300'
                      : 'bg-blue-100 text-blue-900 border-blue-300'
                    : isBorderline
                    ? 'bg-amber-100 text-amber-800 border-amber-200'
                    : 'bg-red-50 text-red-700 border-red-200';

                  const isInsufficient = trial.evaluation_state === 'INSUFFICIENT_INFORMATION';
                  const scoreDisplay =
                    trial.match_score_pct !== null && trial.match_score_pct !== undefined
                      ? `${trial.match_score_pct}% Match`
                      : 'Incomplete — Review Pending';

                  const badgeText =
                    trial.match_status_label ||
                    (isVerifiedEligible
                      ? '✓ Investigator-Verified Eligible'
                      : isPreliminaryMatch
                      ? responseProvenance === 'synthetic_demo'
                        ? 'Preliminary Match (Synthetic Demo)'
                        : 'Preliminary Match (Patient-Reported — Unverified)'
                      : isInsufficient
                      ? '⚠ Insufficient Information — Review Required'
                      : isBorderline
                      ? '⚡ Requires Investigator Review'
                      : '✕ Not Eligible');

                  return (
                    <div
                      key={trial.protocol_id}
                      className="bg-white rounded-3xl border border-linen-300 p-6 shadow-xs space-y-5 transition-all hover:shadow-md"
                    >
                      {/* Trial Card Header */}
                      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-4 border-b border-linen-200">
                        <div>
                          <div className="flex flex-wrap items-center gap-2 font-mono text-[10px]">
                            <span className="font-bold text-charcoal-500">{trial.protocol_id}</span>
                            <span>•</span>
                            <span className="text-charcoal-600">{trial.phase}</span>
                            <span>•</span>
                            <span className="text-charcoal-600">{trial.indication}</span>
                            {trial.protocol_source_type === 'SYNTHETIC_DEMO' && (
                              <span className="px-1.5 py-0.5 rounded bg-linen-100 border border-linen-300 text-charcoal-600 font-semibold">
                                SYNTHETIC DEMO PROTOCOL
                              </span>
                            )}
                          </div>
                          <h3 className="font-serif font-bold text-base text-charcoal-900 mt-1 leading-snug">
                            {trial.title}
                          </h3>
                        </div>

                        <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
                          <span className="px-2.5 py-1 rounded-full text-[11px] font-mono font-semibold border border-linen-300 bg-linen-50 text-charcoal-700">
                            {scoreDisplay}
                          </span>
                          <span className={`px-3 py-1 rounded-full text-xs font-bold font-mono border ${badgeStyle}`}>
                            {badgeText}
                          </span>
                        </div>
                      </div>

                      {trial.match_explanation && (
                        <div className="p-3 bg-linen-50 border border-linen-200 rounded-2xl text-xs text-charcoal-800 leading-relaxed">
                          <span className="font-semibold text-charcoal-900">Screening Rationale: </span>
                          {trial.match_explanation}
                        </div>
                      )}

                      {(trial.has_unverified_protocol_criteria ||
                        trial.has_conflicting_protocol_criteria ||
                        (trial.protocol_review_warnings && trial.protocol_review_warnings.length > 0)) && (
                        <div className="p-3 bg-amber-50 border border-amber-200 rounded-2xl text-xs text-amber-950 space-y-1">
                          <div className="flex items-center gap-1.5 font-semibold">
                            <AlertCircle className="h-3.5 w-3.5 text-amber-600 shrink-0" />
                            <span>
                              {trial.has_conflicting_protocol_criteria
                                ? 'Protocol Contains Conflicting Eligibility Rules — Investigator Verification Required'
                                : 'Protocol Contains Unverified / Incomplete Extraction — Human Review Required'}
                            </span>
                          </div>
                          {trial.protocol_review_warnings?.slice(0, 3).map((warn, wIdx) => (
                            <p key={wIdx} className="text-[11px] text-amber-900 pl-5 leading-snug">
                              {warn}
                            </p>
                          ))}
                        </div>
                      )}

                      {/* Criteria Status Breakdown */}
                      <div className="space-y-2">
                        <span className="text-[10px] font-mono font-bold uppercase tracking-wider text-charcoal-400 block">
                          Eligibility Criteria Breakdown ({trial.passed_criteria_count} of {trial.total_criteria_count} confirmed passed)
                        </span>
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          {trial.criteria_breakdown.map((c, idx) => {
                            const status = c.status || (c.passed ? 'PASS' : 'FAIL');
                            const isUnverifiedCriterion =
                              c.evaluation_state === 'NEEDS_REVIEW' ||
                              (c.review_status !== undefined && c.review_status !== null && c.review_status !== 'VERIFIED');
                            const isVerifiedPass = status === 'PASS' && !isUnverifiedCriterion;
                            const isVerifiedFail = status === 'FAIL' && !isUnverifiedCriterion;
                            const isUnverifiedFail = status === 'FAIL' && isUnverifiedCriterion;

                            const cardStyle = isVerifiedPass
                              ? 'bg-sage-50/50 border-sage-200 text-sage-900'
                              : isVerifiedFail
                              ? 'bg-red-50/70 border-red-200 text-red-900'
                              : 'bg-amber-50/60 border-amber-200 text-amber-900';

                            const statusLabel = isVerifiedPass
                              ? 'Confirmed Pass'
                              : isVerifiedFail
                              ? c.is_hard_rule ? 'Hard Exclusion (Preliminary)' : 'Confirmed Fail (Preliminary)'
                              : isUnverifiedFail
                              ? 'Unverified Rule — Needs Review'
                              : status === 'UNKNOWN'
                              ? 'Unknown / Not Provided'
                              : 'Review Required';

                            return (
                              <div
                                key={`${c.criterion}-${idx}`}
                                className={`p-2.5 rounded-xl border text-xs flex items-start space-x-2.5 ${cardStyle}`}
                              >
                                {isVerifiedPass ? (
                                  <CheckCircle2 className="h-4 w-4 text-sage-600 shrink-0 mt-0.5" />
                                ) : isVerifiedFail ? (
                                  <XCircle className="h-4 w-4 text-red-600 shrink-0 mt-0.5" />
                                ) : (
                                  <AlertCircle className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
                                )}
                                <div className="flex-1 min-w-0">
                                  <div className="flex items-center justify-between gap-1">
                                    <span className="font-semibold truncate">{c.criterion}</span>
                                    <span className="text-[9px] font-mono font-bold uppercase shrink-0 opacity-85">
                                      {statusLabel}
                                    </span>
                                  </div>
                                  <span className="text-[10px] font-mono opacity-80 block">
                                    Patient value: {c.patient_value} (Required: {c.required_threshold})
                                  </span>
                                  <p className="text-[10px] mt-0.5 opacity-90 leading-tight">{c.impact_note}</p>
                                  {c.conflict_details && (
                                    <p className="text-[10px] mt-0.5 font-mono text-red-800">{c.conflict_details}</p>
                                  )}
                                  {c.source_type && c.source_type !== 'SYNTHETIC_DEMO' && (
                                    <span className="text-[9px] font-mono opacity-75 block mt-0.5">
                                      Source: {c.source_type}{c.source_page ? ` (p. ${c.source_page})` : ''} • {c.review_status || 'NEEDS_REVIEW'}
                                    </span>
                                  )}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </div>

                      {/* Recruitment Modernization Box */}
                      {trial.recruitment_acceleration_opportunity && (
                        <div className="p-3.5 bg-blue-50 border border-blue-200 rounded-2xl flex items-start space-x-2.5 text-xs text-blue-900">
                          <Sparkles className="h-4 w-4 text-blue-600 shrink-0 mt-0.5" />
                          <div>
                            <span className="font-serif font-bold text-xs text-blue-950 block">
                              Recruitment Modernization Opportunity
                            </span>
                            <p className="text-[11px] text-blue-800 mt-0.5 leading-relaxed">
                              {trial.recruitment_acceleration_opportunity}
                            </p>
                          </div>
                        </div>
                      )}

                      {/* Burden & Schedule Metrics */}
                      <div className="pt-2 border-t border-linen-200 grid grid-cols-2 sm:grid-cols-4 gap-3 text-center font-mono">
                        <div className="p-2.5 bg-linen-50 rounded-xl border border-linen-200">
                          <span className="text-[9px] text-charcoal-400 block">TOTAL VISITS</span>
                          <span className="font-serif text-lg font-bold text-charcoal-900">
                            {trial.patient_burden_summary.total_study_visits}
                          </span>
                          <span className="text-[9px] text-charcoal-500 block">
                            {trial.patient_burden_summary.study_duration_weeks != null
                              ? `${trial.patient_burden_summary.study_duration_weeks} Study Weeks`
                              : 'Duration Unspecified'}
                          </span>
                        </div>

                        <div className="p-2.5 bg-linen-50 rounded-xl border border-linen-200">
                          <span className="text-[9px] text-charcoal-400 block">CLINIC DWELL</span>
                          <span className="font-serif text-lg font-bold text-charcoal-900">
                            {trial.patient_burden_summary.total_clinic_hours != null
                              ? `${Math.round(trial.patient_burden_summary.total_clinic_hours)}h`
                              : '—'}
                          </span>
                          <span className="text-[9px] text-charcoal-500 block">Cumulative Care</span>
                        </div>

                        <div className="p-2.5 bg-linen-50 rounded-xl border border-linen-200">
                          <span className="text-[9px] text-charcoal-400 block">TRAVEL MILES</span>
                          <span className="font-serif text-lg font-bold text-charcoal-900">
                            {trial.patient_burden_summary.travel_distance_miles !== null &&
                            trial.patient_burden_summary.travel_distance_miles !== undefined
                              ? `${trial.patient_burden_summary.travel_distance_miles} mi`
                              : 'Not provided'}
                          </span>
                          <span className="text-[9px] text-charcoal-500 block">Per Visit</span>
                        </div>

                        <div className="p-2.5 bg-linen-50 rounded-xl border border-linen-200">
                          <span className="text-[9px] text-charcoal-400 block">VIRTUAL VISITS</span>
                          <span className="font-serif text-lg font-bold text-sage-700">
                            {trial.patient_burden_summary.telehealth_eligible_visits}
                          </span>
                          <span className="text-[9px] text-sage-600 block">Telehealth Options</span>
                        </div>
                      </div>

                      {/* Action Bar */}
                      <div className="pt-2 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                        <span className="text-[11px] text-charcoal-500 font-mono">
                          {isVerifiedEligible
                            ? `✓ Investigator-verified eligibility assessment (${screeningMeta?.verified_by || 'Authorized Investigator'})`
                            : isPreliminaryMatch
                            ? 'Preliminary match from unverified inputs — investigator confirmation required before enrollment'
                            : isBorderline
                            ? '⚡ Investigator review required for missing or borderline criteria'
                            : 'Confirmed exclusion criterion applies for this protocol'}
                        </span>

                        {isEnrolled ? (
                          <span className="inline-flex items-center space-x-1.5 px-4 py-2 rounded-xl text-xs font-semibold bg-sage-600 text-white shadow-xs">
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            <span>Interest Registered with Site Coordinator</span>
                          </span>
                        ) : (
                          <button
                            type="button"
                            onClick={() => handleExpressInterest(trial.protocol_id)}
                            className={`inline-flex items-center space-x-1.5 px-4 py-2 rounded-xl text-xs font-semibold transition-all cursor-pointer ${
                              isVerifiedEligible || isPreliminaryMatch || isBorderline
                                ? 'bg-charcoal-900 hover:bg-charcoal-800 text-white shadow-xs'
                                : 'bg-linen-200 text-charcoal-400 cursor-not-allowed'
                            }`}
                            disabled={(!isVerifiedEligible && !isPreliminaryMatch && !isBorderline) || isSubmittingThis}
                          >
                            <span>{isSubmittingThis ? 'Submitting…' : 'Express Interest in Study'}</span>
                            <ArrowRight className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </div>

                      {/* Investigator Clinical Review Disclaimer */}
                      {trial.investigator_disclaimer && (
                        <div className="p-2.5 rounded-xl bg-linen-100/60 border border-linen-200 text-[10px] text-charcoal-500 flex items-center space-x-2">
                          <AlertCircle className="h-3.5 w-3.5 text-charcoal-400 shrink-0" />
                          <span>{trial.investigator_disclaimer}</span>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            {/* Stored Screening & Investigator Verification History */}
            {savedScreenings.length > 0 && (
              <div className="bg-white rounded-3xl border border-linen-300 p-5 shadow-xs space-y-3">
                <div className="flex items-center justify-between border-b border-linen-200 pb-2.5">
                  <div>
                    <h3 className="font-serif font-bold text-sm text-charcoal-900">
                      Screening &amp; Investigator Verification History
                    </h3>
                    <p className="text-[11px] text-charcoal-500 font-mono">
                      Server-recorded provenance and investigator review timestamps
                    </p>
                  </div>
                  <span className="text-[10px] font-mono text-charcoal-500">
                    {savedScreenings.length} Record(s)
                  </span>
                </div>

                <div className="space-y-2">
                  {savedScreenings.slice(0, 5).map((rec) => {
                    const topStatuses = rec.matches.map((m) => m.match_status).join(', ');
                    return (
                      <div
                        key={rec.screening_id}
                        className="p-3 rounded-2xl border border-linen-200 bg-linen-50/70 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs"
                      >
                        <div className="space-y-0.5">
                          <div className="flex items-center space-x-2 font-mono">
                            <span className="font-bold text-charcoal-800">{rec.screening_id}</span>
                            <span
                              className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                                rec.investigator_verified
                                  ? 'bg-sage-100 text-sage-800 border-sage-300'
                                  : rec.is_synthetic_data
                                  ? 'bg-amber-100 text-amber-900 border-amber-300'
                                  : 'bg-blue-100 text-blue-900 border-blue-300'
                              }`}
                            >
                              {rec.investigator_verified
                                ? 'Investigator-Verified'
                                : rec.is_synthetic_data
                                ? 'Synthetic Demo (Unverified)'
                                : 'Patient-Reported Preliminary (Unverified)'}
                            </span>
                          </div>
                          <p className="text-[10px] font-mono text-charcoal-500">
                            Created: {rec.created_at} • Outcomes: {topStatuses || 'Evaluated'}
                          </p>
                          {rec.investigator_verified && rec.verified_by && (
                            <p className="text-[10px] font-mono text-sage-700">
                              Verified by {rec.verified_by}
                              {rec.verified_at ? ` at ${rec.verified_at}` : ''}
                            </p>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

          </div>

        </div>

      </div>
    </div>
  );
};
