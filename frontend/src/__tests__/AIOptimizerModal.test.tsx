import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { AIOptimizerModal } from '../components/AIOptimizerModal';
import type { ClinicalProtocol } from '../types/protocol';
import type { ProtocolAmendmentProposal } from '../types/amendment';

const BASE_PROTOCOL: ClinicalProtocol = {
  protocol_id: 'PS-ONC-2026-001',
  title: 'Test NSCLC Protocol',
  phase: 'Phase III',
  indication: 'NSCLC',
  study_duration_weeks: 52,
  target_enrollment: 250,
  visits: [],
  eligibility: {
    inclusion_criteria: ['Age >= 18', 'eGFR >= 60 mL/min'],
    exclusion_criteria: ['Active brain metastases'],
    structured_filters: { min_age: 18, min_egfr: 60 },
    criteria: [],
    has_unverified_criteria: false,
  },
  burden: {
    composite_pbi_score: 52,
    temporal_burden_score: 40,
    invasive_burden_score: 55,
    cognitive_burden_score: 30,
    total_study_visits: 10,
    total_clinic_hours: 25,
    total_blood_draws: 8,
    total_imaging_scans: 4,
    total_biopsies: 1,
    peak_burden_weeks: [4],
    attrition_risk_tier: 'Moderate',
    clinical_risk_rationale: 'Moderate schedule.',
  },
};

const PROPOSAL_AMD01: ProtocolAmendmentProposal = {
  amendment_id: 'AMD-01',
  category: 'RENAL_FUNCTION',
  title: 'KDIGO Renal Clearance Threshold Calibration (eGFR 60 → 45 mL/min)',
  target_section: 'Section 4.2.1',
  current_clause: 'eGFR >= 60 mL/min',
  proposed_clause: 'eGFR >= 45 mL/min/1.73m2',
  clinical_evidence_rationale: 'Recovers borderline CKD candidates.',
  regulatory_precedent: 'FDA Renal Guidance',
  candidate_yield_lift: 14,
  yield_lift_percentage: 8.5,
  pbi_reduction_points: 0,
  estimated_accrual_acceleration_months: 1.5,
  projected_sponsor_cost_savings_usd: 0,
  health_equity_diversity_impact: 'Improves geriatric accrual.',
  safety_guardrail_conditions: ['Monitor creatinine on C1D1'],
  filter_mutations: { min_egfr: 45 },
  is_recommended: true,
};

describe('AIOptimizerModal persistence and verification safety', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('passes explicit approvedProposal and displays Applied to Session + NEEDS_REVIEW banner for session templates', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(() =>
        Promise.resolve(
          new Response(JSON.stringify([PROPOSAL_AMD01]), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          })
        )
      )
    );

    const onApply = vi.fn().mockResolvedValue(undefined);
    const { rerender } = render(
      <AIOptimizerModal
        isOpen={true}
        onClose={vi.fn()}
        protocol={BASE_PROTOCOL}
        onApplyAmendment={onApply}
        appliedAmendmentIds={[]}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(PROPOSAL_AMD01.title)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Apply Amendment/i }));

    await waitFor(() => {
      expect(onApply).toHaveBeenCalledWith('AMD-01', PROPOSAL_AMD01);
    });

    rerender(
      <AIOptimizerModal
        isOpen={true}
        onClose={vi.fn()}
        protocol={{
          ...BASE_PROTOCOL,
          persisted_to_db: false,
          persistence_status: 'session_only_template',
          eligibility: { ...BASE_PROTOCOL.eligibility, has_unverified_criteria: true },
        }}
        onApplyAmendment={onApply}
        appliedAmendmentIds={['AMD-01']}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/^Applied to Session$/i)).toBeTruthy();
      expect(screen.getAllByText(/NEEDS_REVIEW/).length).toBeGreaterThanOrEqual(1);
      expect(screen.queryByText(/^Applied in DuckDB$/i)).toBeNull();
    });
  });

  it('surfaces backend persistence failures cleanly without showing Persisted in DuckDB', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(() =>
        Promise.resolve(
          new Response(JSON.stringify([PROPOSAL_AMD01]), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          })
        )
      )
    );

    const onApplyFail = vi
      .fn()
      .mockRejectedValue(new Error('Failed to persist amendment and audit event to DuckDB; transaction rolled back.'));

    render(
      <AIOptimizerModal
        isOpen={true}
        onClose={vi.fn()}
        protocol={{ ...BASE_PROTOCOL, persisted_to_db: true }}
        onApplyAmendment={onApplyFail}
        appliedAmendmentIds={[]}
      />
    );

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Apply Amendment/i })).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Apply Amendment/i }));

    await waitFor(() => {
      expect(screen.getByRole('alert').textContent).toContain('transaction rolled back');
    });
    expect(screen.queryByText(/Persisted in DuckDB/i)).toBeNull();
  });
});
