import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { PatientPortal } from '../components/PatientPortal';
import type { AuthUser } from '../types/auth';

const TEST_PATIENT_USER: AuthUser = {
  id: 'usr-patient-test-01',
  name: 'Alex Test',
  email: 'alex.test@example.org',
  role: 'patient',
  provider: 'email',
  token: 'test-patient-jwt',
};

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function fillRequiredClinicalInputs() {
  fireEvent.change(screen.getByLabelText(/Age \(Years\)/i), { target: { value: '60' } });
  fireEvent.change(screen.getByLabelText(/Cancer Stage/i), {
    target: { value: 'Stage IV (Oligometastatic)' },
  });
  fireEvent.change(screen.getByLabelText(/Kidney eGFR/i), { target: { value: '68' } });
  fireEvent.click(screen.getByRole('button', { name: /ECOG 1/i }));
}

describe('PatientPortal clinical safety, provenance, validation & concurrency', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('starts without invented clinical defaults and blocks screening when required fields are missing', async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/v1/patient/interests')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.includes('/api/v1/patient/screenings')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      return Promise.reject(new Error(`Unexpected call: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <PatientPortal
        user={TEST_PATIENT_USER}
        onSignOut={vi.fn()}
        onSwitchPersona={vi.fn()}
        onOpenAuth={vi.fn()}
      />
    );

    expect((screen.getByLabelText(/Age \(Years\)/i) as HTMLInputElement).value).toBe('');
    expect((screen.getByLabelText(/Distance to Hospital/i) as HTMLInputElement).value).toBe('');
    expect((screen.getByLabelText(/Untreated \/ Active Brain Metastases/i) as HTMLSelectElement).value).toBe('');
    expect((screen.getByLabelText(/Treated & Stable Brain Metastases/i) as HTMLSelectElement).value).toBe('');

    fireEvent.click(screen.getByRole('button', { name: /Run Eligibility Screening/i }));

    await waitFor(() => {
      expect(screen.getByText(/Please fix the following clinical inputs before screening/i)).toBeTruthy();
    });
    const screenCalls = fetchMock.mock.calls.filter(([u]) =>
      String(u).includes('/api/v1/patient/screen-eligibility')
    );
    expect(screenCalls).toHaveLength(0);
  });

  it('omits missing optional fields rather than fabricating defaults and never asserts verified_clinical provenance', async () => {
    const capturedPayloads: Array<Record<string, unknown>> = [];
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/api/v1/patient/interests')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.includes('/api/v1/patient/screenings')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.includes('/api/v1/patient/screen-eligibility')) {
        capturedPayloads.push(JSON.parse(String(init?.body || '{}')) as Record<string, unknown>);
        return Promise.resolve(
          new Response(
            JSON.stringify({
              patient_id: TEST_PATIENT_USER.id,
              is_synthetic_data: false,
              data_provenance: 'patient_reported',
              provenance_verified: false,
              data_disclaimer: 'Preliminary patient-reported pre-screen.',
              evaluated_trials_count: 1,
              matches: [
                {
                  protocol_id: 'PS-ONC-2026-001',
                  title: 'Phase III NSCLC Study',
                  indication: 'NSCLC',
                  phase: 'Phase III',
                  match_status: 'REQUIRES_REVIEW',
                  match_score_pct: 66.7,
                  passed_criteria_count: 4,
                  total_criteria_count: 6,
                  criteria_breakdown: [
                    {
                      criterion: 'CNS Metastases (Brain Mets)',
                      category: 'Safety Exclusion',
                      status: 'NEEDS_INVESTIGATOR_REVIEW',
                      passed: false,
                      patient_value: 'Active: Not provided; Treated/Stable: Not provided',
                      required_threshold: 'Active CNS excluded; Treated/stable allowed',
                      impact_note: 'Missing CNS information requires investigator review.',
                      is_hard_rule: true,
                    },
                  ],
                  patient_burden_summary: {
                    pbi_score: 52.0,
                    attrition_risk_tier: 'Moderate',
                    total_study_visits: 10,
                    study_duration_weeks: 52,
                    total_clinic_hours: 22.0,
                    travel_distance_miles: null,
                    telehealth_eligible_visits: 2,
                  },
                  investigator_confirmation_required: true,
                  investigator_disclaimer: 'Requires Principal Investigator confirmation before enrollment.',
                },
              ],
              summary: '1 trial requires investigator review due to unprovided CNS/safety fields.',
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <PatientPortal
        user={TEST_PATIENT_USER}
        onSignOut={vi.fn()}
        onSwitchPersona={vi.fn()}
        onOpenAuth={vi.fn()}
      />
    );

    expect(screen.getByText(/Unprovided optional fields:/i)).toBeTruthy();

    fillRequiredClinicalInputs();
    fireEvent.click(screen.getByRole('button', { name: /Run Eligibility Screening/i }));

    await waitFor(() => {
      expect(screen.getByText(/Phase III NSCLC Study/i)).toBeTruthy();
    });

    expect(capturedPayloads).toHaveLength(1);
    const capturedPayload = capturedPayloads[0];
    expect(capturedPayload.data_provenance).toBe('patient_reported');
    expect(capturedPayload.data_provenance).not.toBe('verified_clinical');
    expect(capturedPayload).not.toHaveProperty('distance_to_center_miles');
    expect(capturedPayload).not.toHaveProperty('has_active_brain_mets');
    expect(capturedPayload).not.toHaveProperty('has_stable_brain_mets');
    expect(capturedPayload).not.toHaveProperty('has_active_autoimmune');
    expect(capturedPayload).not.toHaveProperty('has_egfr_sensitizing_mutation');

    expect(screen.getAllByText(/Patient-Reported \(Unverified by Investigator\)/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Investigator Review Required/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/TRAVEL MILES/i)).toBeTruthy();
    expect(screen.getByText(/^Not provided$/i)).toBeTruthy();
    expect(screen.getByText(/Requires Principal Investigator confirmation before enrollment\./i)).toBeTruthy();
  });

  it('marks synthetic demo walkthrough explicitly and clears stale state when disabled', async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/v1/patient/interests')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <PatientPortal
        user={TEST_PATIENT_USER}
        onSignOut={vi.fn()}
        onSwitchPersona={vi.fn()}
        onOpenAuth={vi.fn()}
      />
    );

    const toggleBtn = screen.getByRole('button', { name: /Load Demo Patient Profile/i });
    fireEvent.click(toggleBtn);
    expect(screen.getByText(/Synthetic Demo Patient Profile Active — Not Real Clinical Data/i)).toBeTruthy();
    expect((screen.getByLabelText(/Age \(Years\)/i) as HTMLInputElement).value).toBe('62');

    fireEvent.click(screen.getByRole('button', { name: /Clear Demo Patient/i }));
    expect((screen.getByLabelText(/Age \(Years\)/i) as HTMLInputElement).value).toBe('');
  });

  it('distinguishes preliminary patient-reported matches from investigator-verified eligibility', async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/v1/patient/interests')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.includes('/api/v1/patient/screenings')) {
        return Promise.resolve(
          new Response(
            JSON.stringify([
              {
                screening_id: 'scr-verified-001',
                patient_id: TEST_PATIENT_USER.id,
                data_provenance: 'investigator_verified',
                is_synthetic_data: false,
                investigator_verified: true,
                verified_by: 'Dr. Elena Vance',
                verified_by_role: 'doctor',
                verified_at: '2026-11-25T12:00:00Z',
                created_at: '2026-11-25T11:30:00Z',
                matches: [
                  {
                    protocol_id: 'PS-ONC-2026-001',
                    title: 'Phase III NSCLC Study',
                    indication: 'NSCLC',
                    phase: 'Phase III',
                    match_status: 'INVESTIGATOR_VERIFIED_ELIGIBLE',
                    match_score_pct: 100,
                    passed_criteria_count: 6,
                    total_criteria_count: 6,
                    criteria_breakdown: [],
                    patient_burden_summary: {
                      pbi_score: 48,
                      attrition_risk_tier: 'Moderate',
                      total_study_visits: 10,
                      total_clinic_hours: 20,
                      travel_distance_miles: 15,
                      telehealth_eligible_visits: 2,
                    },
                  },
                ],
              },
            ]),
            { status: 200 }
          )
        );
      }
      if (url.includes('/api/v1/patient/screen-eligibility')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              screening_id: 'scr-prelim-002',
              patient_id: TEST_PATIENT_USER.id,
              is_synthetic_data: false,
              data_provenance: 'patient_reported',
              provenance_verified: false,
              evaluated_trials_count: 1,
              matches: [
                {
                  protocol_id: 'PS-ONC-2026-001',
                  title: 'Phase III NSCLC Study',
                  indication: 'NSCLC',
                  phase: 'Phase III',
                  match_status: 'PRELIMINARY_MATCH',
                  match_status_label: 'Preliminary Match (Patient-Reported — Unverified)',
                  is_investigator_verified: false,
                  match_score_pct: 100,
                  passed_criteria_count: 6,
                  total_criteria_count: 6,
                  criteria_breakdown: [],
                  patient_burden_summary: {
                    pbi_score: 48,
                    attrition_risk_tier: 'Moderate',
                    total_study_visits: 10,
                    total_clinic_hours: 20,
                    travel_distance_miles: null,
                    telehealth_eligible_visits: 2,
                  },
                },
              ],
              recruitment_support_summary: '1 Preliminary Match (Unverified)',
            }),
            { status: 200 }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <PatientPortal
        user={TEST_PATIENT_USER}
        onSignOut={vi.fn()}
        onSwitchPersona={vi.fn()}
        onOpenAuth={vi.fn()}
      />
    );

    // Loaded verification history clearly displays verified investigator attribution
    await waitFor(() => {
      expect(screen.getByText(/scr-verified-001/i)).toBeTruthy();
      expect(screen.getByText(/Verified by Dr\. Elena Vance/i)).toBeTruthy();
    });

    fillRequiredClinicalInputs();
    fireEvent.click(screen.getByRole('button', { name: /Run Eligibility Screening/i }));

    await waitFor(() => {
      expect(screen.getAllByText(/Preliminary Match \(Patient-Reported — Unverified\)/i).length).toBeGreaterThan(0);
    });
    expect(screen.queryByText(/^✓ Investigator-Verified Eligible$/i)).toBeNull();
    expect(screen.getByText(/investigator confirmation required before enrollment/i)).toBeTruthy();
  });

  it('displays API error responses safely without crashing or showing fake matches', async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/v1/patient/interests')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.includes('/api/v1/patient/screen-eligibility')) {
        return Promise.resolve(
          new Response(JSON.stringify({ detail: 'DuckDB cohort store temporarily unavailable' }), {
            status: 503,
            headers: { 'Content-Type': 'application/json' },
          })
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <PatientPortal
        user={TEST_PATIENT_USER}
        onSignOut={vi.fn()}
        onSwitchPersona={vi.fn()}
        onOpenAuth={vi.fn()}
      />
    );

    fillRequiredClinicalInputs();
    fireEvent.click(screen.getByRole('button', { name: /Run Eligibility Screening/i }));

    await waitFor(() => {
      expect(screen.getByText(/DuckDB cohort store temporarily unavailable/i)).toBeTruthy();
    });
  });

  it('aborts in-flight screening when profile is reset and ignores late stale responses', async () => {
    const firstDeferred = createDeferred<Response>();
    let firstAborted = false;

    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/api/v1/patient/interests')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.includes('/api/v1/patient/screenings')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.includes('/api/v1/patient/screen-eligibility')) {
        init?.signal?.addEventListener('abort', () => {
          firstAborted = true;
        });
        return firstDeferred.promise;
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <PatientPortal
        user={TEST_PATIENT_USER}
        onSignOut={vi.fn()}
        onSwitchPersona={vi.fn()}
        onOpenAuth={vi.fn()}
      />
    );

    fillRequiredClinicalInputs();
    fireEvent.click(screen.getByRole('button', { name: /Run Eligibility Screening/i }));

    // Reset Form while first request is still pending -> must abort Signal
    fireEvent.click(screen.getByRole('button', { name: /Reset Form/i }));

    expect(firstAborted).toBe(true);

    // Late resolution of aborted request must not render stale trial matches
    firstDeferred.resolve(
      new Response(
        JSON.stringify({
          patient_id: TEST_PATIENT_USER.id,
          data_provenance: 'patient_reported',
          matches: [
            {
              protocol_id: 'STALE-ID',
              title: 'Stale Trial Result',
              indication: 'NSCLC',
              phase: 'Phase III',
              match_status: 'PRELIMINARY_MATCH',
              match_score_pct: 100,
              passed_criteria_count: 1,
              total_criteria_count: 1,
              criteria_breakdown: [],
              patient_burden_summary: {
                pbi_score: 40,
                attrition_risk_tier: 'Low',
                total_study_visits: 5,
                total_clinic_hours: 10,
                travel_distance_miles: null,
                telehealth_eligible_visits: 1,
              },
            },
          ],
          summary: 'Stale summary',
        }),
        { status: 200 }
      )
    );
    await Promise.resolve();
    expect(screen.queryByText(/Stale Trial Result/i)).toBeNull();
  });

  it('displays Incomplete — Review Pending and protocol conflict warnings when match_score_pct is null', async () => {
    const fetchMock = vi.fn().mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/patient/screenings') || url.includes('/api/v1/patient/interests')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.endsWith('/api/v1/patient/screen-eligibility')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              screening_id: 'SCR-CONFLICT-01',
              patient_id: TEST_PATIENT_USER.id,
              data_provenance: 'patient_reported',
              provenance_verified: false,
              is_synthetic_data: false,
              matches: [
                {
                  protocol_id: 'PS-EXT-CONFLICT-01',
                  title: 'Conflicting Trial Extraction',
                  indication: 'NSCLC',
                  phase: 'Phase II',
                  match_status: 'REQUIRES_REVIEW',
                  match_status_label: 'Requires Investigator Review (Conflicting Protocol Criteria)',
                  evaluation_state: 'INSUFFICIENT_INFORMATION',
                  eligibility_classification: 'REQUIRES_INVESTIGATOR_REVIEW',
                  protocol_source_type: 'UPLOADED_PROTOCOL',
                  is_investigator_verified: false,
                  match_score_pct: null,
                  passed_criteria_count: 1,
                  total_criteria_count: 2,
                  has_unverified_protocol_criteria: true,
                  has_conflicting_protocol_criteria: true,
                  protocol_review_warnings: ['Conflicting renal eGFR/CrCl cutoffs detected: 45, 60 mL/min.'],
                  criteria_breakdown: [
                    {
                      criterion: 'Conflicting renal clearance (eGFR) thresholds detected',
                      category: 'Protocol Extraction Conflict',
                      status: 'NEEDS_INVESTIGATOR_REVIEW',
                      passed: false,
                      patient_value: 'Pending protocol resolution',
                      required_threshold: 'Conflicting or ambiguous in protocol',
                      impact_note: 'Human verification required.',
                      source_type: 'PDF_EXTRACTED',
                      source_page: 2,
                      review_status: 'AMBIGUOUS',
                      conflict_details: 'Conflicting renal eGFR/CrCl cutoffs detected: 45, 60 mL/min.',
                    },
                  ],
                  patient_burden_summary: {
                    pbi_score: null,
                    attrition_risk_tier: 'Unspecified',
                    total_study_visits: 0,
                    study_duration_weeks: null,
                    total_clinic_hours: null,
                    travel_distance_miles: null,
                    telehealth_eligible_visits: 0,
                  },
                },
              ],
              recruitment_support_summary: 'Review required.',
            }),
            { status: 200 }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <PatientPortal
        user={TEST_PATIENT_USER}
        onSignOut={vi.fn()}
        onSwitchPersona={vi.fn()}
        onOpenAuth={vi.fn()}
      />
    );

    fillRequiredClinicalInputs();
    fireEvent.click(screen.getByRole('button', { name: /Run Eligibility Screening/i }));

    await waitFor(() => {
      expect(screen.getByText(/Incomplete — Review Pending/i)).toBeTruthy();
      expect(screen.getByText(/Protocol Contains Conflicting Eligibility Rules/i)).toBeTruthy();
      expect(screen.getAllByText(/Conflicting renal eGFR\/CrCl cutoffs detected/i).length).toBeGreaterThanOrEqual(1);
    });
  });

  it('allows adolescent/pediatric screening ages (0-120) when submitting patient inputs', async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/v1/patient/screenings') || url.includes('/api/v1/patient/interests')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.endsWith('/api/v1/patient/screen-eligibility')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              screening_id: 'SCR-ADO-15',
              patient_id: TEST_PATIENT_USER.id,
              data_provenance: 'patient_reported',
              provenance_verified: false,
              is_synthetic_data: false,
              matches: [],
              recruitment_support_summary: 'Evaluated.',
            }),
            { status: 200 }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <PatientPortal
        user={TEST_PATIENT_USER}
        onSignOut={vi.fn()}
        onSwitchPersona={vi.fn()}
        onOpenAuth={vi.fn()}
      />
    );

    fireEvent.change(screen.getByLabelText(/Age \(Years\)/i), { target: { value: '15' } });
    fireEvent.change(screen.getByLabelText(/Cancer Stage/i), { target: { value: 'Stage IV (Oligometastatic)' } });
    fireEvent.click(screen.getByRole('button', { name: /ECOG 0/i }));
    fireEvent.change(screen.getByLabelText(/Kidney eGFR/i), { target: { value: '85' } });
    fireEvent.click(screen.getByRole('button', { name: /Run Eligibility Screening/i }));

    await waitFor(() => {
      const screenCalls = fetchMock.mock.calls.filter(([u]) =>
        String(u).endsWith('/api/v1/patient/screen-eligibility')
      );
      expect(screenCalls).toHaveLength(1);
    });
  });

  it('renders unverified failing criterion as Needs Review amber badge rather than Hard Exclusion and shows match_explanation', async () => {
    const fetchMock = vi.fn().mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/patient/screenings') || url.includes('/api/v1/patient/interests')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.endsWith('/api/v1/patient/screen-eligibility')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              screening_id: 'SCR-UNVER-FAIL-01',
              patient_id: TEST_PATIENT_USER.id,
              data_provenance: 'patient_reported',
              provenance_verified: false,
              is_synthetic_data: false,
              matches: [
                {
                  protocol_id: 'PS-EXT-UNVER-01',
                  title: 'Unverified AI CNS Criterion Study',
                  indication: 'NSCLC',
                  phase: 'Phase II',
                  match_status: 'REQUIRES_REVIEW',
                  match_status_label: 'Requires Investigator Review (Unverified Criterion Not Met — Not Excluded)',
                  evaluation_state: 'NEEDS_REVIEW',
                  eligibility_classification: 'REQUIRES_INVESTIGATOR_REVIEW',
                  protocol_source_type: 'UPLOADED_PROTOCOL',
                  is_investigator_verified: false,
                  match_score_pct: null,
                  passed_criteria_count: 1,
                  total_criteria_count: 2,
                  has_unverified_protocol_criteria: true,
                  has_conflicting_protocol_criteria: false,
                  protocol_review_warnings: [
                    'Unverified criterion failure(s) (CNS Metastasis Status) require investigator verification.',
                  ],
                  match_explanation:
                    'Patient did not meet unverified protocol criterion/criteria (CNS Metastasis Status). Unverified criteria must never establish ineligibility automatically.',
                  criteria_breakdown: [
                    {
                      criterion: 'CNS Metastasis Status',
                      category: 'Exclusion',
                      status: 'FAIL',
                      evaluation_state: 'NEEDS_REVIEW',
                      passed: false,
                      patient_value: 'Active CNS metastases',
                      required_threshold: 'No active CNS metastases',
                      impact_note: 'UNVERIFIED PROTOCOL CRITERION — REQUIRES INVESTIGATOR REVIEW.',
                      is_hard_rule: true,
                      source_type: 'AI_EXTRACTED',
                      review_status: 'NEEDS_REVIEW',
                    },
                  ],
                  patient_burden_summary: {
                    pbi_score: 40,
                    attrition_risk_tier: 'Moderate',
                    total_study_visits: 6,
                    study_duration_weeks: 24,
                    total_clinic_hours: 12,
                    travel_distance_miles: 10,
                    telehealth_eligible_visits: 1,
                  },
                },
              ],
              recruitment_support_summary: 'Review required.',
            }),
            { status: 200 }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <PatientPortal
        user={TEST_PATIENT_USER}
        onSignOut={vi.fn()}
        onSwitchPersona={vi.fn()}
        onOpenAuth={vi.fn()}
      />
    );

    fillRequiredClinicalInputs();
    fireEvent.click(screen.getByRole('button', { name: /Run Eligibility Screening/i }));

    await waitFor(() => {
      expect(screen.getByText(/Unverified Rule — Needs Review/i)).toBeTruthy();
      expect(screen.getByText(/Screening Rationale:/i)).toBeTruthy();
      expect(screen.getByText(/must never establish ineligibility automatically/i)).toBeTruthy();
      expect(screen.queryByText(/Hard Exclusion/i)).toBeNull();
      expect(screen.queryByText(/Confirmed Fail/i)).toBeNull();
    });
  });
});
