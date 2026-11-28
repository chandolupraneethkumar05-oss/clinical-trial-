import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { StudioWorkspace } from '../components/StudioWorkspace';
import type { ClinicalProtocol } from '../types/protocol';
import type { AuthUser } from '../types/auth';

const DOCTOR_USER: AuthUser = {
  id: 'doc-001',
  name: 'Dr. Elena Vance',
  email: 'elena.vance@novartis.com',
  role: 'doctor',
  organization: 'Novartis',
  provider: 'email',
  token: 'doc-jwt-token',
};

const INCOMPLETE_PROTOCOL: ClinicalProtocol = {
  protocol_id: 'PS-EXT-CONFLICT-99',
  nct_id: null,
  title: 'Uploaded Incomplete Conflicting Trial',
  phase: 'Unspecified',
  indication: 'Unspecified',
  study_duration_weeks: null,
  target_enrollment: null,
  visits: [],
  eligibility: {
    inclusion_criteria: [],
    exclusion_criteria: [],
    structured_filters: {},
    criteria: [
      {
        criterion_id: 'CRIT-EGFR',
        description: 'Conflicting renal clearance (eGFR) thresholds detected',
        criterion_type: 'CONFLICT',
        clinical_parameter: 'egfr_ml_min',
        comparator: 'UNSPECIFIED',
        threshold: null,
        source_type: 'PDF_EXTRACTED',
        source_page: 2,
        source_text: 'eGFR >= 60 mL/min in Sec 4 vs CrCl >= 45 in Sec 5',
        validation_status: 'AMBIGUOUS',
        review_status: 'AMBIGUOUS',
        conflict_details: 'Conflicting renal eGFR/CrCl cutoffs detected: 45, 60 mL/min.',
      },
      {
        criterion_id: 'CRIT-ECOG',
        description: 'ECOG performance status threshold not specified in uploaded protocol',
        criterion_type: 'MISSING',
        clinical_parameter: 'ecog_score',
        comparator: 'UNSPECIFIED',
        threshold: null,
        source_type: 'UNKNOWN',
        validation_status: 'UNEXTRACTED',
        review_status: 'UNEXTRACTED',
      },
    ],
    extraction_warnings: [
      'Some eligibility criteria could not be reliably extracted. Human review is required before using these criteria for screening.',
      'Conflicting renal eGFR/CrCl cutoffs detected: 45, 60 mL/min.',
    ],
    has_unverified_criteria: true,
    has_conflicting_criteria: true,
    missing_required_domains: ['egfr_ml_min', 'ecog_score', 'age'],
  },
  burden: {
    composite_pbi_score: 0.0,
    temporal_burden_score: 0.0,
    invasive_burden_score: 0.0,
    cognitive_burden_score: 0.0,
    total_study_visits: 0,
    total_clinic_hours: 0.0,
    total_blood_draws: 0,
    total_imaging_scans: 0,
    total_biopsies: 0,
    peak_burden_weeks: [],
    attrition_risk_tier: 'Low',
    clinical_risk_rationale: 'No protocol visits scheduled.',
  },
  extraction_status: 'partial_extraction',
};

describe('StudioWorkspace clinical provenance, unspecified criteria, and investigator verification', () => {
  beforeEach(() => {
    localStorage.setItem('protocolshield_user', JSON.stringify(DOCTOR_USER));
  });

  afterEach(() => {
    cleanup();
    localStorage.clear();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('displays Not specified / Unknown for omitted filters and human review warning without invented cutoffs', () => {
    render(
      <StudioWorkspace
        protocol={INCOMPLETE_PROTOCOL}
        totalCohortSize={10000}
        funnelData={null}
        retentionCurve={[]}
        benchmarks={[]}
        user={DOCTOR_USER}
        onBackToLanding={vi.fn()}
        onSimulateFunnel={vi.fn()}
        onCalculateRetention={vi.fn()}
        onOpenUpload={vi.fn()}
        onOpenAuth={vi.fn()}
        onSignOut={vi.fn()}
        onSwitchPersona={vi.fn()}
        onSwitchTemplate={vi.fn()}
      />
    );

    expect(screen.getByText(/Conflicting Eligibility Criteria Detected — Human Resolution Required/i)).toBeTruthy();
    expect(screen.getAllByText(/Not specified in protocol \(exploratory counterfactual\)/i).length).toBeGreaterThanOrEqual(4);
    expect(screen.getAllByText('Not specified / Unknown').length).toBeGreaterThanOrEqual(4);
    expect(screen.getByText(/No inclusion criteria were reliably extracted/i)).toBeTruthy();
    expect(screen.getByText(/No exclusion criteria were reliably extracted/i)).toBeTruthy();
  });

  it('lets a doctor verify and resolve criteria via /criteria/verify and updates workspace state', async () => {
    const verifiedProto: ClinicalProtocol = {
      ...INCOMPLETE_PROTOCOL,
      extraction_status: 'human_verified',
      eligibility: {
        ...INCOMPLETE_PROTOCOL.eligibility,
        structured_filters: { min_egfr: 50, max_ecog: 1 },
        has_unverified_criteria: false,
        has_conflicting_criteria: false,
        extraction_warnings: [],
        criteria_verified_by: 'elena.vance@novartis.com',
        criteria_verified_at: '2026-11-28T16:00:00Z',
        criteria: [
          {
            criterion_id: 'CRIT-EGFR',
            description: 'Minimum eGFR (mL/min/1.73m2): 50',
            criterion_type: 'INCLUSION',
            clinical_parameter: 'egfr_ml_min',
            threshold: 50,
            source_type: 'HUMAN_VERIFIED',
            validation_status: 'VALIDATED',
            review_status: 'VERIFIED',
          },
        ],
      },
    };

    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(verifiedProto), { status: 200 })
    );
    vi.stubGlobal('fetch', fetchMock);
    const onProtocolUpdated = vi.fn();

    render(
      <StudioWorkspace
        protocol={INCOMPLETE_PROTOCOL}
        totalCohortSize={10000}
        funnelData={null}
        retentionCurve={[]}
        benchmarks={[]}
        user={DOCTOR_USER}
        onBackToLanding={vi.fn()}
        onSimulateFunnel={vi.fn()}
        onCalculateRetention={vi.fn()}
        onOpenUpload={vi.fn()}
        onOpenAuth={vi.fn()}
        onSignOut={vi.fn()}
        onSwitchPersona={vi.fn()}
        onSwitchTemplate={vi.fn()}
        onProtocolUpdated={onProtocolUpdated}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Review & Verify Criteria/i }));

    const egfrInput = screen.getByLabelText(/Min eGFR \(mL\/min\)/i) as HTMLInputElement;
    const ecogInput = screen.getByLabelText(/Max ECOG \(0-4\)/i) as HTMLInputElement;
    fireEvent.change(egfrInput, { target: { value: '50' } });
    fireEvent.change(ecogInput, { target: { value: '1' } });

    fireEvent.click(screen.getByRole('button', { name: /Confirm & Save Verified Criteria/i }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining('/api/v1/protocol/PS-EXT-CONFLICT-99/criteria/verify'),
        expect.objectContaining({ method: 'POST' })
      );
      expect(onProtocolUpdated).toHaveBeenCalledWith(
        expect.objectContaining({ extraction_status: 'human_verified' })
      );
    });
  });
});
