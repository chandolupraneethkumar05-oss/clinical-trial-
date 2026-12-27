import { useState, useCallback } from 'react';
import type { FC, DragEvent } from 'react';
import type { 
  ClinicalProtocol, 
  FunnelSimulationResult, 
  RetentionPoint, 
  BenchmarkTrial,
  Visit,
  Procedure
} from '../types/protocol';
import type { AuthUser } from '../types/auth';
import type { ProtocolAmendmentProposal } from '../types/amendment';
import { apiUrl, extractApiErrorMessage, getStoredAuthToken, parseJsonSafe } from '../lib/api';
import { ScheduleOfEventsMatrix } from './ScheduleOfEventsMatrix';
import { BurdenOverviewTab } from './BurdenOverviewTab';
import { WhatIfSensitivityConsole } from './WhatIfSensitivityConsole';
import { BenchmarkGrid } from './BenchmarkGrid';
import { AuditTrailView } from './AuditTrailView';
import type {
  AuditEvent,
  AuditVerificationStatus,
  ManagedUserAccount,
  PatientInterestSummary,
  PatientScreeningRecord,
} from '../types/audit';
import { ProtocolInspectorDrawer } from './ProtocolInspectorDrawer';
import { AIOptimizerModal } from './AIOptimizerModal';
import { UserMenu } from './UserMenu';
import { 
  ArrowLeft, 
  Download, 
  Database, 
  FileText, 
  FileCheck2,
  Printer,
  Upload,
  X,
  SlidersHorizontal,
  Calendar,
  Activity,
  ShieldCheck,
  Sparkles,
  Zap,
  FlaskConical,
  Dna,
  CheckCircle2,
  AlertTriangle,
  BarChart3,
  ChevronDown,
  ChevronUp,
  Settings2,
} from 'lucide-react';

export type StudioTab = 'sandbox' | 'soe' | 'overview' | 'benchmarks' | 'audit';

interface StudioWorkspaceProps {
  protocol: ClinicalProtocol;
  totalCohortSize: number;
  funnelData: FunnelSimulationResult | null;
  retentionCurve: RetentionPoint[];
  benchmarks: BenchmarkTrial[];
  benchmarksDisclaimer?: string | null;
  benchmarksError?: string | null;
  onRetryBenchmarks?: () => void;
  simulationError?: string | null;
  user: AuthUser | null;
  activeTab?: StudioTab;
  onTabChange?: (tab: StudioTab) => void;
  onBackToLanding: () => void;
  onSimulateFunnel: (criteria: Record<string, unknown>, signal?: AbortSignal) => Promise<FunnelSimulationResult>;
  onCalculateRetention: (
    enrolled: number,
    pbi: number,
    durationWeeks?: number,
    peakWeeks?: number[],
    signal?: AbortSignal
  ) => Promise<RetentionPoint[]>;
  onSimulationUpdated?: (funnel: FunnelSimulationResult, retention: RetentionPoint[]) => void;
  onOpenUpload: () => void;
  onOpenAuth: () => void;
  onSignOut: () => void;
  onSwitchPersona: () => void;
  onReplayTour?: () => void;
  onSwitchTemplate: (type: 'nsclc' | 'tnbc' | 'myeloma') => void;
  onUploadFile?: (file: File) => void;
  onApplyAmendment?: (
    amendmentId: string,
    approvedProposal?: ProtocolAmendmentProposal,
    baseProtocolOverride?: ClinicalProtocol
  ) => Promise<ClinicalProtocol | void>;
  onProtocolUpdated?: (updatedProtocol: ClinicalProtocol) => void | Promise<void>;
  onUnauthorized?: () => void;
  appliedAmendmentIds?: string[];
  auditEvents?: AuditEvent[];
  auditLoading?: boolean;
  auditError?: string | null;
  onRetryAudit?: () => void;
  auditVerification?: AuditVerificationStatus | null;
  patientScreenings?: PatientScreeningRecord[];
  verifyingScreeningId?: string | null;
  screeningVerifyError?: string | null;
  onVerifyScreening?: (screeningId: string) => Promise<void>;
  patientInterests?: PatientInterestSummary[];
  adminUsers?: ManagedUserAccount[];
  promotingUserId?: string | null;
  userPromoteError?: string | null;
  onPromoteUser?: (userId: string, targetRole: 'doctor' | 'admin') => Promise<void>;
  onBackToAdmin?: () => void;
}

export const StudioWorkspace: FC<StudioWorkspaceProps> = ({
  protocol,
  totalCohortSize,
  funnelData,
  retentionCurve,
  benchmarks,
  benchmarksDisclaimer = null,
  benchmarksError = null,
  onRetryBenchmarks,
  simulationError = null,
  user,
  activeTab,
  onTabChange,
  onBackToLanding,
  onSimulateFunnel,
  onCalculateRetention,
  onSimulationUpdated,
  onOpenUpload,
  onOpenAuth,
  onSignOut,
  onSwitchPersona,
  onReplayTour,
  onSwitchTemplate,
  onUploadFile,
  onApplyAmendment,
  onProtocolUpdated,
  onUnauthorized,
  appliedAmendmentIds = [],
  auditEvents = [],
  auditLoading = false,
  auditError = null,
  onRetryAudit,
  auditVerification = null,
  patientScreenings = [],
  verifyingScreeningId = null,
  screeningVerifyError = null,
  onVerifyScreening,
  patientInterests = [],
  adminUsers = [],
  promotingUserId = null,
  userPromoteError = null,
  onPromoteUser,
  onBackToAdmin,
}) => {
  const [internalTab, setInternalTab] = useState<StudioTab>('sandbox');
  const currentTab = activeTab ?? internalTab;
  const handleSetTab = (tab: StudioTab) => {
    setInternalTab(tab);
    onTabChange?.(tab);
  };

  const [selectedVisit, setSelectedVisit] = useState<Visit | null>(null);
  const [selectedProcedure, setSelectedProcedure] = useState<Procedure | null>(null);
  const [showExportModal, setShowExportModal] = useState<boolean>(false);
  const [exportPdfLoading, setExportPdfLoading] = useState<boolean>(false);
  const [exportPdfError, setExportPdfError] = useState<string | null>(null);
  const [showOptimizerModal, setShowOptimizerModal] = useState<boolean>(false);
  const [showCriteriaVerifyEditor, setShowCriteriaVerifyEditor] = useState<boolean>(false);
  const [verifyDraftProtoId, setVerifyDraftProtoId] = useState<string>('');
  const [draftMinEgfr, setDraftMinEgfr] = useState<string>('');
  const [draftMaxEcog, setDraftMaxEcog] = useState<string>('');
  const [draftMinAge, setDraftMinAge] = useState<string>('');
  const [draftMaxAge, setDraftMaxAge] = useState<string>('');
  const [draftMaxPriorLines, setDraftMaxPriorLines] = useState<string>('');
  const [draftCnsRule, setDraftCnsRule] = useState<'unspecified' | 'allow_stable' | 'exclude_all'>('unspecified');
  const [draftVerifyNotes, setDraftVerifyNotes] = useState<string>('');
  const [verifySaving, setVerifySaving] = useState<boolean>(false);
  const [verifyError, setVerifyError] = useState<string | null>(null);
  const [verifySuccessMsg, setVerifySuccessMsg] = useState<string | null>(null);

  const openVerifyEditor = useCallback(() => {
    const sf = protocol.eligibility?.structured_filters ?? {};
    setVerifyDraftProtoId(protocol.protocol_id);
    setDraftMinEgfr(typeof sf.min_egfr === 'number' ? String(sf.min_egfr) : '');
    setDraftMaxEcog(typeof sf.max_ecog === 'number' ? String(sf.max_ecog) : '');
    setDraftMinAge(typeof sf.min_age === 'number' ? String(sf.min_age) : '');
    setDraftMaxAge(typeof sf.max_age === 'number' ? String(sf.max_age) : '');
    setDraftMaxPriorLines(typeof sf.max_prior_lines === 'number' ? String(sf.max_prior_lines) : '');
    if (typeof sf.allow_stable_brain_mets === 'boolean') {
      setDraftCnsRule(sf.allow_stable_brain_mets ? 'allow_stable' : 'exclude_all');
    } else {
      setDraftCnsRule('unspecified');
    }
    setDraftVerifyNotes('');
    setVerifyError(null);
    setVerifySuccessMsg(null);
    setShowCriteriaVerifyEditor(true);
  }, [protocol]);

  const handleSaveVerifiedCriteria = async () => {
    if (verifySaving) return;
    setVerifySaving(true);
    setVerifyError(null);
    setVerifySuccessMsg(null);
    try {
      const nextFilters: Record<string, unknown> = {
        ...(protocol.eligibility?.structured_filters ?? {}),
      };
      const setNumeric = (key: string, raw: string, parser: (v: string) => number) => {
        const trimmed = raw.trim();
        if (!trimmed) {
          delete nextFilters[key];
          return;
        }
        const parsed = parser(trimmed);
        if (!Number.isFinite(parsed)) {
          throw new Error(`Invalid numeric value for ${key}: "${trimmed}"`);
        }
        nextFilters[key] = parsed;
      };
      setNumeric('min_egfr', draftMinEgfr, Number);
      setNumeric('max_ecog', draftMaxEcog, (v) => parseInt(v, 10));
      setNumeric('min_age', draftMinAge, (v) => parseInt(v, 10));
      setNumeric('max_age', draftMaxAge, (v) => parseInt(v, 10));
      setNumeric('max_prior_lines', draftMaxPriorLines, (v) => parseInt(v, 10));

      if (draftCnsRule === 'unspecified') {
        delete nextFilters.exclude_active_brain_mets;
        delete nextFilters.allow_stable_brain_mets;
      } else if (draftCnsRule === 'allow_stable') {
        nextFilters.exclude_active_brain_mets = true;
        nextFilters.allow_stable_brain_mets = true;
      } else {
        nextFilters.exclude_active_brain_mets = true;
        nextFilters.allow_stable_brain_mets = false;
      }

      const headers: Record<string, string> = { 'Content-Type': 'application/json' };
      const token = getStoredAuthToken();
      if (token) headers.Authorization = `Bearer ${token}`;

      const res = await fetch(
        apiUrl(`/api/v1/protocol/${encodeURIComponent(protocol.protocol_id)}/criteria/verify`),
        {
          method: 'POST',
          headers,
          body: JSON.stringify({
            structured_filters: nextFilters,
            notes: draftVerifyNotes.trim() || undefined,
          }),
        }
      );
      if (res.status === 401) {
        onUnauthorized?.();
        return;
      }
      const data = await parseJsonSafe(res);
      if (!res.ok) {
        throw new Error(extractApiErrorMessage(data, `Verification failed (HTTP ${res.status}).`));
      }
      const verifiedProto = data as ClinicalProtocol;
      await onProtocolUpdated?.(verifiedProto);
      await onRetryAudit?.();
      setShowCriteriaVerifyEditor(false);
      setVerifySuccessMsg('Protocol criteria verified and saved to DuckDB.');
    } catch (err: unknown) {
      setVerifyError(err instanceof Error ? err.message : 'Unable to save verified criteria.');
    } finally {
      setVerifySaving(false);
    }
  };

  const handleDownloadPdfDossier = async () => {
    setExportPdfLoading(true);
    setExportPdfError(null);
    try {
      const headers: Record<string, string> = { 'Content-Type': 'application/json' };
      const token = getStoredAuthToken();
      if (token) headers.Authorization = `Bearer ${token}`;
      const res = await fetch(apiUrl('/api/v1/protocol/export-dossier'), {
        method: 'POST',
        credentials: 'include',
        headers,
        body: JSON.stringify({
          protocol,
          funnel_data: funnelData,
          total_cohort_size: totalCohortSize,
          applied_amendment_ids: appliedAmendmentIds,
        }),
      });
      if (res.status === 401) {
        onUnauthorized?.();
        return;
      }
      if (!res.ok) {
        const errData = await parseJsonSafe(res);
        throw new Error(extractApiErrorMessage(errData, `Failed to generate PDF dossier (HTTP ${res.status}).`));
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${protocol.protocol_id || 'protocol'}_feasibility_dossier.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err: unknown) {
      setExportPdfError(err instanceof Error ? err.message : 'Unable to download PDF dossier.');
    } finally {
      setExportPdfLoading(false);
    }
  };

  const handleDownloadStandardExport = async (standard: 'usdm' | 'fhir' | 'odm') => {
    setExportPdfError(null);
    try {
      const headers: Record<string, string> = {};
      const token = getStoredAuthToken();
      if (token) headers.Authorization = `Bearer ${token}`;
      const res = await fetch(
        apiUrl(`/api/v1/protocol/${encodeURIComponent(protocol.protocol_id)}/export/${standard}`),
        { credentials: 'include', headers }
      );
      if (!res.ok) {
        const errData = await parseJsonSafe(res);
        throw new Error(extractApiErrorMessage(errData, `Failed to export ${standard.toUpperCase()} (HTTP ${res.status}).`));
      }
      const blob = await res.blob();
      const ext = standard === 'odm' ? 'xml' : 'json';
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${protocol.protocol_id || 'protocol'}_${standard}.${ext}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err: unknown) {
      setExportPdfError(err instanceof Error ? err.message : `Unable to export ${standard.toUpperCase()}.`);
    }
  };

  const handleDownloadJsonDossier = () => {
    const packet = {
      exported_at: new Date().toISOString(),
      protocol,
      funnel_simulation: funnelData,
      applied_amendment_ids: appliedAmendmentIds,
      cohort_size: totalCohortSize,
    };
    const blob = new Blob([JSON.stringify(packet, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${protocol.protocol_id || 'protocol'}_feasibility_dossier.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };
  const [activeLinkedClause, setActiveLinkedClause] = useState<string | null>('inc-0');
  const [isHeaderDragging, setIsHeaderDragging] = useState<boolean>(false);
  const [sandboxShowGroundTruth, setSandboxShowGroundTruth] = useState<boolean>(true);
  const [wideTabShowGroundTruth, setWideTabShowGroundTruth] = useState<boolean>(false);
  const isGroundTruthVisible = currentTab === 'sandbox' ? sandboxShowGroundTruth : wideTabShowGroundTruth;
  const toggleGroundTruth = () => {
    if (currentTab === 'sandbox') {
      setSandboxShowGroundTruth((v) => !v);
    } else {
      setWideTabShowGroundTruth((v) => !v);
    }
  };

  // Determine active canonical template type using exact protocol IDs (I-6 fix)
  const currentTemplateType =
    protocol.protocol_id === 'PS-ONC-2026-002'
      ? 'tnbc'
      : protocol.protocol_id === 'PS-ONC-2026-003'
      ? 'myeloma'
      : protocol.protocol_id === 'PS-ONC-2026-001'
      ? 'nsclc'
      : null;

  // Inline Drag and Drop Handler
  const handleDragOver = useCallback((e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsHeaderDragging(true);
  }, []);

  const handleDragLeave = useCallback((e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsHeaderDragging(false);
  }, []);

  const handleDrop = useCallback((e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsHeaderDragging(false);
    const file = e.dataTransfer.files[0];
    const isPdf = file && (file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf'));
    if (isPdf && onUploadFile) {
      onUploadFile(file);
    } else {
      onOpenUpload();
    }
  }, [onUploadFile, onOpenUpload]);

  return (
    <div className="min-h-screen bg-linen-100 flex flex-col font-sans text-charcoal-900 selection:bg-terracotta-100 selection:text-terracotta-700">
      
      {/* ─────────────────────────────────────────────────────────────
          SLIM STUDIO TOP HEADER & NAVIGATION TABS
         ───────────────────────────────────────────────────────────── */}
      <header className="sticky top-0 z-40 bg-linen-50/95 backdrop-blur-md border-b border-linen-300">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-14 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              type="button"
              onClick={onBackToLanding}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium text-charcoal-700 bg-white border border-linen-300 hover:bg-linen-200 transition-colors shadow-2xs cursor-pointer whitespace-nowrap shrink-0"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Overview</span>
            </button>

            {onBackToAdmin && (
              <button
                type="button"
                onClick={onBackToAdmin}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-semibold text-amber-900 bg-amber-50 border border-amber-300 hover:bg-amber-100 transition-colors cursor-pointer whitespace-nowrap shrink-0"
              >
                <Settings2 className="h-3.5 w-3.5" />
                <span>Admin Console</span>
              </button>
            )}

            <div className="flex items-center gap-2 border-l border-linen-300 pl-2.5 min-w-0">
              <span className="font-serif font-bold text-sm text-charcoal-900 tracking-tight whitespace-nowrap truncate">
                {protocol.protocol_id}
              </span>
              <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-linen-200 text-charcoal-700 border border-linen-300 whitespace-nowrap shrink-0">
                {protocol.phase}
              </span>
              {protocol.source_filename && (
                <span className="hidden md:inline-flex items-center gap-1 text-[10px] font-mono px-2 py-0.5 rounded-full bg-sage-100 text-sage-800 border border-sage-200 whitespace-nowrap shrink-0">
                  <FileText className="h-2.5 w-2.5 text-sage-600" />
                  <span>{protocol.extracted_page_count ? `PDF · ${protocol.extracted_page_count}pp` : 'PDF'}</span>
                </span>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {/* DuckDB Cohort Counter */}
            <div className="hidden lg:flex items-center gap-1.5 text-xs text-charcoal-700 bg-white px-2.5 py-1.5 rounded-lg border border-linen-300 whitespace-nowrap">
              <Database className="h-3.5 w-3.5 text-sage-600 shrink-0" />
              <strong className="font-mono text-charcoal-900">{totalCohortSize.toLocaleString()}</strong>
              <span className="text-[11px] text-charcoal-500">patients</span>
            </div>

            {/* AI Protocol Optimizer Trigger */}
            <button
              type="button"
              data-tour-id="studio-optimizer"
              onClick={() => setShowOptimizerModal(true)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg bg-gradient-to-r from-terracotta-600 to-amber-600 hover:brightness-110 text-white shadow-2xs transition-all cursor-pointer whitespace-nowrap"
            >
              <Sparkles className="h-3.5 w-3.5 text-white" />
              <span>
                AI Optimizer{appliedAmendmentIds.length > 0 ? ` (${appliedAmendmentIds.length})` : ''}
              </span>
            </button>

            {/* Export Feasibility Dossier */}
            <button
              type="button"
              data-tour-id="studio-export"
              onClick={() => setShowExportModal(true)}
              className="hidden sm:inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg bg-charcoal-900 hover:bg-charcoal-800 text-white shadow-2xs transition-colors cursor-pointer whitespace-nowrap"
            >
              <Download className="h-3.5 w-3.5 text-terracotta-200" />
              <span>Export</span>
            </button>

            {/* User Profile / Auth Menu */}
            <UserMenu
              user={user}
              onOpenAuth={onOpenAuth}
              onSignOut={onSignOut}
              onSwitchPersona={onSwitchPersona}
              onReplayTour={onReplayTour}
            />
          </div>
        </div>

        {/* ── Clean Slim Tab Navigation Bar ───────────────────────────────── */}
        <div className="border-t border-linen-200 bg-white/85">
          <div
            data-tour-id="studio-tabs"
            className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex items-center gap-1 overflow-x-auto no-scrollbar"
          >
            <button
              type="button"
              onClick={() => handleSetTab('sandbox')}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2.5 text-xs border-b-2 transition-colors whitespace-nowrap cursor-pointer ${
                currentTab === 'sandbox'
                  ? 'border-terracotta-600 text-charcoal-950 font-semibold'
                  : 'border-transparent text-charcoal-500 hover:text-charcoal-900 hover:bg-linen-100/60'
              }`}
            >
              <SlidersHorizontal className="h-3.5 w-3.5 text-terracotta-600 shrink-0" />
              <span>Sensitivity Sandbox</span>
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded-full bg-terracotta-50 text-terracotta-700 border border-terracotta-200">
                {funnelData ? `${funnelData.final_eligible_count}` : '…'}
              </span>
            </button>

            <button
              type="button"
              onClick={() => handleSetTab('soe')}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2.5 text-xs border-b-2 transition-colors whitespace-nowrap cursor-pointer ${
                currentTab === 'soe'
                  ? 'border-sage-600 text-charcoal-950 font-semibold'
                  : 'border-transparent text-charcoal-500 hover:text-charcoal-900 hover:bg-linen-100/60'
              }`}
            >
              <Calendar className="h-3.5 w-3.5 text-sage-600 shrink-0" />
              <span>Schedule of Assessments</span>
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded-full bg-sage-50 text-sage-700 border border-sage-200">
                {protocol.visits.length} visits
              </span>
            </button>

            <button
              type="button"
              onClick={() => handleSetTab('overview')}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2.5 text-xs border-b-2 transition-colors whitespace-nowrap cursor-pointer ${
                currentTab === 'overview'
                  ? 'border-indigo-600 text-charcoal-950 font-semibold'
                  : 'border-transparent text-charcoal-500 hover:text-charcoal-900 hover:bg-linen-100/60'
              }`}
            >
              <Activity className="h-3.5 w-3.5 text-indigo-600 shrink-0" />
              <span>Burden &amp; Equity</span>
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">
                PBI {protocol.burden.composite_pbi_score}
              </span>
            </button>

            <button
              type="button"
              onClick={() => handleSetTab('benchmarks')}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2.5 text-xs border-b-2 transition-colors whitespace-nowrap cursor-pointer ${
                currentTab === 'benchmarks'
                  ? 'border-teal-600 text-charcoal-950 font-semibold'
                  : 'border-transparent text-charcoal-500 hover:text-charcoal-900 hover:bg-linen-100/60'
              }`}
            >
              <BarChart3 className="h-3.5 w-3.5 text-teal-600 shrink-0" />
              <span>Peer Benchmarks</span>
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded-full bg-teal-50 text-teal-700 border border-teal-200">
                {benchmarks.length} Trials
              </span>
            </button>

            <button
              type="button"
              onClick={() => handleSetTab('audit')}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2.5 text-xs border-b-2 transition-colors whitespace-nowrap cursor-pointer ${
                currentTab === 'audit'
                  ? 'border-amber-600 text-charcoal-950 font-semibold'
                  : 'border-transparent text-charcoal-500 hover:text-charcoal-900 hover:bg-linen-100/60'
              }`}
            >
              <ShieldCheck className="h-3.5 w-3.5 text-amber-600 shrink-0" />
              <span>Audit Trail</span>
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200">
                SHA-256
              </span>
            </button>
          </div>
        </div>
      </header>

      {/* ─────────────────────────────────────────────────────────────
          MAIN STUDIO BODY: STREAMLINED TOOLBAR + ADAPTIVE WORKSPACE
         ───────────────────────────────────────────────────────────── */}
      <div className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-5 space-y-4">
        {/* Scrollable Protocol Template & PDF Drop Strip */}
        <div className="bg-white rounded-2xl border border-linen-300 px-4 py-3 shadow-2xs flex flex-col lg:flex-row items-stretch lg:items-center justify-between gap-3">
          <div data-tour-id="studio-templates" className="flex flex-wrap items-center gap-2">
            <span className="text-[10px] font-mono uppercase tracking-widest text-charcoal-500 mr-1">
              Protocol:
            </span>
            <button
              type="button"
              onClick={() => onSwitchTemplate('nsclc')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all cursor-pointer whitespace-nowrap ${
                currentTemplateType === 'nsclc'
                  ? 'bg-terracotta-600 text-white shadow-2xs font-semibold'
                  : 'bg-linen-100 text-charcoal-700 hover:bg-linen-200 border border-linen-200'
              }`}
            >
              <Zap className="h-3 w-3" />
              <span>Phase III NSCLC</span>
            </button>

            <button
              type="button"
              onClick={() => onSwitchTemplate('tnbc')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all cursor-pointer whitespace-nowrap ${
                currentTemplateType === 'tnbc'
                  ? 'bg-sage-600 text-white shadow-2xs font-semibold'
                  : 'bg-linen-100 text-charcoal-700 hover:bg-linen-200 border border-linen-200'
              }`}
            >
              <FlaskConical className="h-3 w-3" />
              <span>Phase II TNBC</span>
            </button>

            <button
              type="button"
              onClick={() => onSwitchTemplate('myeloma')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all cursor-pointer whitespace-nowrap ${
                currentTemplateType === 'myeloma'
                  ? 'bg-indigo-600 text-white shadow-2xs font-semibold'
                  : 'bg-linen-100 text-charcoal-700 hover:bg-linen-200 border border-linen-200'
              }`}
            >
              <Dna className="h-3 w-3" />
              <span>Phase III Myeloma</span>
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 justify-between lg:justify-end">
            {currentTab === 'sandbox' && (
              <button
                type="button"
                onClick={toggleGroundTruth}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium bg-linen-100 hover:bg-linen-200 text-charcoal-700 border border-linen-300 cursor-pointer whitespace-nowrap"
              >
                <FileText className="h-3.5 w-3.5 text-terracotta-600" />
                <span>{isGroundTruthVisible ? 'Hide Protocol Text' : 'Show Protocol Text'}</span>
                {isGroundTruthVisible ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
              </button>
            )}

            <div
              data-tour-id="studio-upload"
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              onDrop={handleDrop}
              onClick={onOpenUpload}
              className={`flex items-center justify-between px-3 py-1.5 rounded-xl border border-dashed transition-all cursor-pointer ${
                isHeaderDragging
                  ? 'bg-terracotta-50 border-terracotta-500 text-terracotta-900'
                  : 'bg-linen-50 hover:bg-linen-100 border-linen-300 hover:border-terracotta-400 text-charcoal-700'
              }`}
            >
              <div className="flex items-center gap-2 text-xs">
                <Upload className="h-3.5 w-3.5 text-terracotta-600 shrink-0" />
                <span className="font-mono text-[11px] whitespace-nowrap">
                  Drop / Upload Protocol PDF
                </span>
              </div>
              <span className="ml-2.5 text-[10px] font-mono px-2 py-0.5 rounded bg-charcoal-900 text-white whitespace-nowrap">
                Browse
              </span>
            </div>
          </div>
        </div>

        {/* Full-Width Protocol Summary Strip on Matrix / Burden / Benchmarks / Audit Views */}
        {currentTab !== 'sandbox' && (
          <div className="bg-white/90 rounded-xl border border-linen-300 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex flex-wrap items-center gap-2 min-w-0">
              <span className="font-serif font-bold text-charcoal-900 truncate max-w-xl">
                {protocol.title}
              </span>
              <span className="text-[11px] font-mono px-2 py-0.5 rounded-full bg-linen-100 border border-linen-200 text-charcoal-700 whitespace-nowrap">
                {protocol.indication}
              </span>
              <span className="text-[11px] font-mono text-charcoal-500 whitespace-nowrap">
                Target N={protocol.target_enrollment != null ? protocol.target_enrollment : 'Unspecified'} •{' '}
                {protocol.study_duration_weeks != null
                  ? `${protocol.study_duration_weeks} weeks`
                  : 'Duration Unspecified'}
              </span>
            </div>
            <button
              type="button"
              onClick={toggleGroundTruth}
              className="text-[11px] font-mono text-terracotta-700 hover:underline cursor-pointer whitespace-nowrap"
            >
              {isGroundTruthVisible ? 'Hide Eligibility Clauses' : 'Inspect Eligibility Clauses'}
            </button>
          </div>
        )}

        {(() => {
          const isSyntheticProto =
            protocol.extraction_status === 'synthetic_demo' ||
            ['PS-ONC-2026-001', 'PS-ONC-2026-002', 'PS-ONC-2026-003'].includes(protocol.protocol_id);
          const isOcrOrFailed =
            protocol.extraction_status === 'ocr_required' ||
            protocol.extraction_status === 'extraction_failed';
          const hasReviewNeeds =
            Boolean(protocol.eligibility?.has_unverified_criteria) ||
            Boolean(protocol.eligibility?.has_conflicting_criteria) ||
            protocol.extraction_status === 'partial_extraction' ||
            protocol.extraction_status === 'gemini_structured' ||
            protocol.extraction_status === 'heuristic_fallback';
          const isHumanVerified =
            protocol.extraction_status === 'human_verified' ||
            Boolean(protocol.eligibility?.criteria_verified_at);
          const canReviewVerify =
            !isSyntheticProto && (user?.role === 'doctor' || user?.role === 'admin');
          const warnings = protocol.eligibility?.extraction_warnings ?? [];

          return (
            <div className="space-y-3 mb-4">
              {verifySuccessMsg && (
                <div className="p-3 bg-sage-50 border border-sage-200 rounded-2xl flex items-center justify-between gap-2 text-xs text-sage-900">
                  <div className="flex items-center gap-2">
                    <CheckCircle2 className="h-4 w-4 text-sage-600 shrink-0" />
                    <span className="font-semibold">{verifySuccessMsg}</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => setVerifySuccessMsg(null)}
                    className="text-[11px] font-mono text-sage-700 hover:underline cursor-pointer"
                  >
                    Dismiss
                  </button>
                </div>
              )}

              {isHumanVerified && (
                <div className="p-3 bg-sage-50 border border-sage-200 rounded-2xl flex flex-wrap items-center justify-between gap-2 text-xs text-sage-900">
                  <div className="flex items-center gap-2">
                    <ShieldCheck className="h-4 w-4 text-sage-700 shrink-0" />
                    <div>
                      <span className="font-serif font-bold block">Investigator-Verified Eligibility Criteria</span>
                      <span className="text-[11px] font-mono text-sage-800">
                        Verified by {protocol.eligibility?.criteria_verified_by || 'Authorized Investigator'}
                        {protocol.eligibility?.criteria_verified_at ? ` • ${protocol.eligibility.criteria_verified_at}` : ''}
                      </span>
                    </div>
                  </div>
                  {canReviewVerify && (
                    <button
                      type="button"
                      onClick={openVerifyEditor}
                      className="px-3 py-1 rounded-full border border-sage-300 bg-white hover:bg-sage-100 text-[11px] font-mono font-semibold text-sage-900 cursor-pointer"
                    >
                      Edit Verified Criteria
                    </button>
                  )}
                </div>
              )}

              {(isOcrOrFailed || hasReviewNeeds) && (
                <div
                  className={`p-3.5 rounded-2xl border flex flex-col sm:flex-row sm:items-start justify-between gap-3 text-xs shadow-2xs ${
                    isOcrOrFailed || protocol.eligibility?.has_conflicting_criteria
                      ? 'bg-red-50 border-red-200 text-red-950'
                      : 'bg-amber-50 border-amber-200 text-amber-950'
                  }`}
                >
                  <div className="flex items-start gap-3 flex-1">
                    <AlertTriangle
                      className={`h-4 w-4 shrink-0 mt-0.5 ${
                        isOcrOrFailed || protocol.eligibility?.has_conflicting_criteria
                          ? 'text-red-600'
                          : 'text-amber-600'
                      }`}
                    />
                    <div className="flex-1 space-y-1">
                      <span className="font-serif font-bold text-xs block">
                        {protocol.extraction_status === 'ocr_required'
                          ? 'OCR Required — Scanned / Image-Only PDF Detected'
                          : protocol.extraction_status === 'extraction_failed'
                          ? 'Protocol Extraction Failed — Manual Review Required'
                          : protocol.eligibility?.has_conflicting_criteria
                          ? 'Conflicting Eligibility Criteria Detected — Human Resolution Required'
                          : 'Human Review Required Before Screening'}
                      </span>
                      <p className="text-[11px] leading-relaxed font-sans">
                        {warnings[0] ||
                          protocol.extraction_notes ||
                          'Some eligibility criteria could not be reliably extracted. Human review is required before using these criteria for screening.'}
                      </p>
                      {warnings.length > 1 && (
                        <ul className="list-disc pl-4 space-y-0.5 text-[11px] font-mono">
                          {warnings.slice(1, 4).map((w, idx) => (
                            <li key={idx}>{w}</li>
                          ))}
                        </ul>
                      )}
                      {(protocol.eligibility?.missing_required_domains?.length ?? 0) > 0 && (
                        <p className="text-[10px] font-mono opacity-85">
                          Unspecified domains (never defaulted):{' '}
                          {protocol.eligibility.missing_required_domains!.join(', ')}
                        </p>
                      )}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-white/80 border border-current/20 font-semibold uppercase">
                      {protocol.extraction_status || 'review_required'}
                    </span>
                    {canReviewVerify && (
                      <button
                        type="button"
                        onClick={openVerifyEditor}
                        className="px-3 py-1.5 rounded-full bg-charcoal-900 hover:bg-charcoal-800 text-white text-[11px] font-semibold cursor-pointer whitespace-nowrap"
                      >
                        Review & Verify Criteria
                      </button>
                    )}
                  </div>
                </div>
              )}

              {showCriteriaVerifyEditor && verifyDraftProtoId === protocol.protocol_id && (
                <div className="p-4 bg-white border-2 border-charcoal-900 rounded-2xl shadow-md space-y-3 text-xs">
                  <div className="flex items-center justify-between border-b border-linen-200 pb-2">
                    <div>
                      <h4 className="font-serif font-bold text-sm text-charcoal-900">
                        Investigator Eligibility Criteria Verification ({protocol.protocol_id})
                      </h4>
                      <p className="text-[11px] text-charcoal-500">
                        Leave any parameter blank to keep it explicitly unspecified in protocol rules. Confirming stamps HUMAN_VERIFIED provenance.
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => setShowCriteriaVerifyEditor(false)}
                      className="p-1 text-charcoal-400 hover:text-charcoal-700 cursor-pointer"
                      aria-label="Close criteria verification editor"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>

                  {verifyError && (
                    <div className="p-2.5 bg-red-50 border border-red-200 rounded-xl text-red-800 font-mono text-[11px]">
                      {verifyError}
                    </div>
                  )}

                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 font-mono">
                    <label className="space-y-1">
                      <span className="text-[10px] font-bold text-charcoal-600 uppercase block">Min eGFR (mL/min)</span>
                      <input
                        type="number"
                        step="1"
                        placeholder="Unspecified"
                        value={draftMinEgfr}
                        onChange={(e) => setDraftMinEgfr(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-linen-300 text-xs bg-linen-50 focus:outline-none focus:border-charcoal-900"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="text-[10px] font-bold text-charcoal-600 uppercase block">Max ECOG (0-4)</span>
                      <input
                        type="number"
                        step="1"
                        min="0"
                        max="4"
                        placeholder="Unspecified"
                        value={draftMaxEcog}
                        onChange={(e) => setDraftMaxEcog(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-linen-300 text-xs bg-linen-50 focus:outline-none focus:border-charcoal-900"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="text-[10px] font-bold text-charcoal-600 uppercase block">Min Age (Years)</span>
                      <input
                        type="number"
                        step="1"
                        placeholder="Unspecified"
                        value={draftMinAge}
                        onChange={(e) => setDraftMinAge(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-linen-300 text-xs bg-linen-50 focus:outline-none focus:border-charcoal-900"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="text-[10px] font-bold text-charcoal-600 uppercase block">Max Age (Years)</span>
                      <input
                        type="number"
                        step="1"
                        placeholder="Unspecified"
                        value={draftMaxAge}
                        onChange={(e) => setDraftMaxAge(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-linen-300 text-xs bg-linen-50 focus:outline-none focus:border-charcoal-900"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="text-[10px] font-bold text-charcoal-600 uppercase block">Max Prior Lines</span>
                      <input
                        type="number"
                        step="1"
                        min="0"
                        max="10"
                        placeholder="Unspecified"
                        value={draftMaxPriorLines}
                        onChange={(e) => setDraftMaxPriorLines(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-linen-300 text-xs bg-linen-50 focus:outline-none focus:border-charcoal-900"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="text-[10px] font-bold text-charcoal-600 uppercase block">CNS Metastases Rule</span>
                      <select
                        value={draftCnsRule}
                        onChange={(e) =>
                          setDraftCnsRule(e.target.value as 'unspecified' | 'allow_stable' | 'exclude_all')
                        }
                        className="w-full px-2.5 py-1.5 rounded-lg border border-linen-300 text-xs bg-linen-50 focus:outline-none focus:border-charcoal-900"
                      >
                        <option value="unspecified">Unspecified</option>
                        <option value="allow_stable">Allow Stable Treated (Exclude Active)</option>
                        <option value="exclude_all">Exclude Any Known CNS</option>
                      </select>
                    </label>
                  </div>

                  <label className="block space-y-1">
                    <span className="text-[10px] font-mono font-bold text-charcoal-600 uppercase block">
                      Investigator Verification Notes
                    </span>
                    <input
                      type="text"
                      placeholder="e.g., Confirmed against Protocol Section 4.1 p. 22"
                      value={draftVerifyNotes}
                      onChange={(e) => setDraftVerifyNotes(e.target.value)}
                      className="w-full px-3 py-1.5 rounded-lg border border-linen-300 text-xs bg-linen-50 focus:outline-none focus:border-charcoal-900"
                    />
                  </label>

                  <div className="flex justify-end gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => setShowCriteriaVerifyEditor(false)}
                      className="px-3.5 py-1.5 rounded-full border border-linen-300 text-charcoal-700 hover:bg-linen-100 cursor-pointer"
                    >
                      Cancel
                    </button>
                    <button
                      type="button"
                      disabled={verifySaving}
                      onClick={() => void handleSaveVerifiedCriteria()}
                      className="px-4 py-1.5 rounded-full bg-sage-700 hover:bg-sage-800 text-white font-semibold disabled:opacity-50 cursor-pointer"
                    >
                      {verifySaving ? 'Saving Verification…' : 'Confirm & Save Verified Criteria'}
                    </button>
                  </div>
                </div>
              )}
            </div>
          );
        })()}

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          
          {/* Ground-Truth Protocol Deconstruction Column (shown alongside Sandbox, or toggled on wide views) */}
          {isGroundTruthVisible && (
            <div className={currentTab === 'sandbox' ? 'lg:col-span-5 space-y-4' : 'lg:col-span-4 space-y-4'}>
            <div className="bg-white rounded-2xl border border-linen-300 p-5 shadow-xs">
              
              <div className="flex items-center justify-between pb-3 border-b border-linen-200 gap-2">
                <div className="flex items-center space-x-2">
                  <FileText className="h-4 w-4 text-terracotta-600" />
                  <h3 className="font-serif font-bold text-sm text-charcoal-900">
                    Protocol Ground Truth
                  </h3>
                </div>
                <span className={`text-[10px] font-mono px-2 py-0.5 rounded-full whitespace-nowrap ${
                  protocol.extraction_status === 'human_verified' || protocol.eligibility?.criteria_verified_at
                    ? 'bg-sage-100 text-sage-800 border border-sage-300 font-bold'
                    : protocol.extraction_status === 'synthetic_demo'
                    ? 'bg-linen-200 text-charcoal-800 font-semibold'
                    : protocol.extraction_status === 'ocr_required' || protocol.extraction_status === 'extraction_failed'
                    ? 'bg-red-100 text-red-800 border border-red-200 font-bold'
                    : protocol.eligibility?.has_unverified_criteria || protocol.extraction_status === 'partial_extraction' || protocol.extraction_status === 'gemini_structured'
                    ? 'bg-amber-100 text-amber-900 border border-amber-200 font-bold'
                    : protocol.extracted_page_count
                    ? 'bg-sage-100 text-sage-800 border border-sage-200 font-bold'
                    : 'bg-linen-200 text-charcoal-700'
                }`}>
                  {protocol.extraction_status === 'human_verified' || protocol.eligibility?.criteria_verified_at
                    ? 'HUMAN-VERIFIED'
                    : protocol.extraction_status === 'synthetic_demo'
                    ? 'SYNTHETIC DEMO TEMPLATE'
                    : protocol.extraction_status === 'ocr_required'
                    ? 'OCR REQUIRED'
                    : protocol.extraction_status === 'extraction_failed'
                    ? 'EXTRACTION FAILED'
                    : protocol.extraction_status === 'gemini_structured'
                    ? 'AI-EXTRACTED (REVIEW)'
                    : protocol.extraction_status === 'partial_extraction'
                    ? 'PARTIAL EXTRACTION'
                    : protocol.extracted_page_count
                    ? 'PARSED FROM PDF'
                    : 'LINKED EVIDENCE'}
                </span>
              </div>

              <div className="mt-3 space-y-3 text-xs text-charcoal-800 font-serif leading-relaxed max-h-[640px] overflow-y-auto pr-1">
                
                {/* Protocol Meta Card */}
                <div className="p-3 bg-linen-50 rounded-xl border border-linen-200">
                  <span className="text-[10px] font-mono uppercase text-charcoal-500 block mb-1">
                    Official Protocol Title
                  </span>
                  <p className="font-bold text-charcoal-900 text-xs leading-snug">
                    {protocol.title}
                  </p>
                  
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-white text-charcoal-800 border border-linen-300 font-semibold">
                      {protocol.indication}
                    </span>
                    <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-white text-charcoal-700 border border-linen-300">
                      Target N={protocol.target_enrollment != null ? protocol.target_enrollment : 'Unspecified'}
                    </span>
                    <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-white text-charcoal-700 border border-linen-300">
                      {protocol.study_duration_weeks != null
                        ? `${protocol.study_duration_weeks} Weeks`
                        : 'Duration Unspecified'}
                    </span>
                  </div>
                </div>

                {/* Extracted Structured Biomarker Filters (always honest about missing/unknown values) */}
                {protocol.eligibility?.structured_filters && (
                  <div className="p-3 bg-charcoal-950 text-white rounded-xl space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[10px] font-mono uppercase text-terracotta-300 font-bold tracking-wider">
                        Extracted Ingestion Filters (Active in DuckDB)
                      </span>
                      {protocol.eligibility.criteria && protocol.eligibility.criteria.length > 0 && (
                        <span className="text-[9px] font-mono px-1.5 py-0.5 rounded bg-charcoal-800 text-sage-300 border border-charcoal-700">
                          {protocol.eligibility.criteria.filter((c) => c.review_status === 'VERIFIED' || c.validation_status === 'VALIDATED').length}/
                          {protocol.eligibility.criteria.length} verified
                        </span>
                      )}
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-[11px] font-mono">
                      <div className="p-1.5 rounded bg-charcoal-900 border border-charcoal-800">
                        <span className="text-charcoal-400 block text-[9px]">eGFR THRESHOLD:</span>
                        {protocol.eligibility.structured_filters.min_egfr != null ? (
                          <strong className="text-terracotta-400">≥ {protocol.eligibility.structured_filters.min_egfr} mL/min</strong>
                        ) : (
                          <span className="text-amber-300/90">Not specified / Unknown</span>
                        )}
                      </div>
                      <div className="p-1.5 rounded bg-charcoal-900 border border-charcoal-800">
                        <span className="text-charcoal-400 block text-[9px]">PERFORMANCE STATUS:</span>
                        {protocol.eligibility.structured_filters.max_ecog != null ? (
                          <strong className="text-sage-400">ECOG ≤ {protocol.eligibility.structured_filters.max_ecog}</strong>
                        ) : (
                          <span className="text-amber-300/90">Not specified / Unknown</span>
                        )}
                      </div>
                      <div className="p-1.5 rounded bg-charcoal-900 border border-charcoal-800">
                        <span className="text-charcoal-400 block text-[9px]">MINIMUM AGE:</span>
                        {protocol.eligibility.structured_filters.min_age != null ? (
                          <span className="text-white">≥ {protocol.eligibility.structured_filters.min_age} Yrs</span>
                        ) : (
                          <span className="text-amber-300/90">Not specified / Unknown</span>
                        )}
                      </div>
                      <div className="p-1.5 rounded bg-charcoal-900 border border-charcoal-800">
                        <span className="text-charcoal-400 block text-[9px]">PRIOR THERAPY LINES:</span>
                        {protocol.eligibility.structured_filters.max_prior_lines != null ? (
                          <span className="text-white">≤ {protocol.eligibility.structured_filters.max_prior_lines}</span>
                        ) : (
                          <span className="text-amber-300/90">Not specified / Unknown</span>
                        )}
                      </div>
                    </div>
                  </div>
                )}

                {/* Structured Criteria Evidence & Provenance List */}
                {protocol.eligibility?.criteria && protocol.eligibility.criteria.length > 0 && (
                  <div className="p-3 bg-linen-50 rounded-xl border border-linen-200 space-y-2">
                    <div className="flex items-center justify-between text-[10px] font-mono uppercase text-charcoal-600 font-bold">
                      <span>Criterion Provenance & Review Status</span>
                      {(user?.role === 'doctor' || user?.role === 'admin') &&
                        protocol.extraction_status !== 'synthetic_demo' &&
                        !['PS-ONC-2026-001', 'PS-ONC-2026-002', 'PS-ONC-2026-003'].includes(protocol.protocol_id) && (
                          <button
                            type="button"
                            onClick={openVerifyEditor}
                            className="text-terracotta-700 hover:underline cursor-pointer normal-case font-semibold"
                          >
                            Review & Verify
                          </button>
                        )}
                    </div>
                    <div className="space-y-1.5 max-h-52 overflow-y-auto pr-1">
                      {protocol.eligibility.criteria.map((c) => {
                        const rStatus = c.review_status || 'NEEDS_REVIEW';
                        const isAmbig = rStatus === 'AMBIGUOUS' || c.criterion_type === 'CONFLICT';
                        const isUnext = rStatus === 'UNEXTRACTED' || c.criterion_type === 'MISSING';
                        return (
                          <div
                            key={c.criterion_id}
                            className={`p-2 rounded-lg border text-[11px] font-sans ${
                              isAmbig
                                ? 'bg-red-50 border-red-200 text-red-900'
                                : isUnext || rStatus === 'NEEDS_REVIEW'
                                ? 'bg-amber-50 border-amber-200 text-amber-900'
                                : 'bg-white border-linen-300 text-charcoal-800'
                            }`}
                          >
                            <div className="flex items-center justify-between gap-2 font-mono text-[9px]">
                              <span className="font-bold">{c.clinical_parameter}</span>
                              <span>
                                {c.source_type || 'UNKNOWN'} • {rStatus}
                                {c.source_page ? ` • p.${c.source_page}` : ''}
                              </span>
                            </div>
                            <p className="font-medium mt-0.5">{c.description}</p>
                            {c.conflict_details && (
                              <p className="text-[10px] font-mono text-red-800 mt-0.5">{c.conflict_details}</p>
                            )}
                            {c.source_text && (
                              <p className="text-[10px] italic text-charcoal-500 mt-0.5 line-clamp-2">
                                “{c.source_text}”
                              </p>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* AI Optimizer Interactive Callout Banner */}
                <div
                  onClick={() => setShowOptimizerModal(true)}
                  className="p-3.5 bg-gradient-to-br from-charcoal-950 via-charcoal-900 to-terracotta-950 text-white rounded-xl border border-terracotta-500/40 shadow-xs cursor-pointer hover:border-terracotta-400 transition-all group"
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="text-[10px] font-mono uppercase tracking-wider text-terracotta-400 font-bold flex items-center space-x-1">
                      <Sparkles className="h-3 w-3 text-terracotta-400" />
                      <span>AI Protocol Optimizer</span>
                    </span>
                    <span className="text-[9px] font-mono px-2 py-0.5 rounded-full bg-terracotta-500/20 text-terracotta-300 border border-terracotta-500/40 font-bold">
                      {appliedAmendmentIds.length} Applied
                    </span>
                  </div>
                  <p className="text-xs font-serif font-bold text-linen-100 group-hover:text-white leading-snug">
                    FDA-Aligned Protocol Redline Advisor
                  </p>
                  <p className="text-[11px] text-charcoal-300 font-sans mt-0.5">
                    Evaluate eGFR, CNS, biopsy, and PK burden amendments in real time against the {totalCohortSize.toLocaleString()}-patient cohort.
                  </p>
                  <div className="mt-2 flex items-center space-x-1 text-[11px] text-terracotta-400 font-mono font-bold group-hover:translate-x-0.5 transition-transform">
                    <span>Inspect Redline Diff & 1-Click Apply</span>
                    <span>→</span>
                  </div>
                </div>

                {/* Dynamic Inclusion Criteria */}
                <div className="space-y-1.5 pt-1">
                  <div className="flex items-center justify-between text-[10px] font-mono text-sage-800 font-bold uppercase tracking-wider">
                    <span>Inclusion Criteria ({protocol.eligibility?.inclusion_criteria?.length ?? 0})</span>
                    <span className="text-charcoal-400 font-normal">Click to Inspect</span>
                  </div>

                  {(protocol.eligibility?.inclusion_criteria ?? []).length === 0 ? (
                    <div className="p-2.5 rounded-xl border border-amber-200 bg-amber-50 text-amber-900 text-[11px] font-mono">
                      No inclusion criteria were reliably extracted from this protocol document.
                    </div>
                  ) : (
                    (protocol.eligibility?.inclusion_criteria ?? []).slice(0, 6).map((criterion, i) => {
                      const clauseId = `inc-${i}`;
                      const isSelected = activeLinkedClause === clauseId;
                      return (
                        <div
                          key={clauseId}
                          onClick={() => setActiveLinkedClause(clauseId)}
                          className={`p-2.5 rounded-xl cursor-pointer transition-all border ${
                            isSelected
                              ? 'bg-sage-50 border-2 border-sage-500 shadow-2xs'
                              : 'bg-white border-linen-300 hover:bg-linen-50'
                          }`}
                        >
                          <div className="flex items-start space-x-2">
                            <CheckCircle2 className="h-3.5 w-3.5 text-sage-600 mt-0.5 flex-shrink-0" />
                            <p className="text-charcoal-900 text-xs leading-snug">
                              {criterion}
                            </p>
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>

                {/* Dynamic Exclusion Criteria */}
                <div className="space-y-1.5 pt-2">
                  <div className="flex items-center justify-between text-[10px] font-mono text-terracotta-700 font-bold uppercase tracking-wider">
                    <span>Exclusion Bottlenecks ({protocol.eligibility?.exclusion_criteria?.length ?? 0})</span>
                    <span className="text-charcoal-400 font-normal">Risk Points</span>
                  </div>

                  {(protocol.eligibility?.exclusion_criteria ?? []).length === 0 ? (
                    <div className="p-2.5 rounded-xl border border-amber-200 bg-amber-50 text-amber-900 text-[11px] font-mono">
                      No exclusion criteria were reliably extracted from this protocol document.
                    </div>
                  ) : (
                    (protocol.eligibility?.exclusion_criteria ?? []).slice(0, 5).map((criterion, i) => {
                      const clauseId = `exc-${i}`;
                      const isSelected = activeLinkedClause === clauseId;
                      return (
                        <div
                          key={clauseId}
                          onClick={() => setActiveLinkedClause(clauseId)}
                          className={`p-2.5 rounded-xl cursor-pointer transition-all border ${
                            isSelected
                              ? 'bg-terracotta-50 border-2 border-terracotta-500 shadow-2xs'
                              : 'bg-white border-linen-300 hover:bg-linen-50'
                          }`}
                        >
                          <div className="flex items-start justify-between gap-1">
                            <div className="flex items-start space-x-2">
                              <AlertTriangle className="h-3.5 w-3.5 text-terracotta-600 mt-0.5 flex-shrink-0" />
                              <p className="text-charcoal-900 text-xs leading-snug">
                                {criterion}
                              </p>
                            </div>
                            <span className="text-[9px] font-mono px-1.5 py-0.5 rounded bg-terracotta-100 text-terracotta-800 font-bold flex-shrink-0">
                              EXCL
                            </span>
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              </div>
            </div>
          </div>
          )}

          {/* Main Intelligence Workspace Column (Adaptive Full-Width on Matrix / Benchmarks / Audit) */}
          <div
            className={
              isGroundTruthVisible
                ? currentTab === 'sandbox'
                  ? 'lg:col-span-7 space-y-4'
                  : 'lg:col-span-8 space-y-4'
                : 'lg:col-span-12 space-y-4'
            }
          >
            
            {currentTab === 'sandbox' && (
              <WhatIfSensitivityConsole
                protocol={protocol}
                initialFunnel={funnelData}
                initialRetention={retentionCurve}
                simulationError={simulationError}
                onSimulateFunnel={onSimulateFunnel}
                onCalculateRetention={onCalculateRetention}
                onSimulationUpdated={onSimulationUpdated}
              />
            )}

            {currentTab === 'soe' && (
              <ScheduleOfEventsMatrix
                visits={protocol.visits}
                peakWeeks={protocol.burden.peak_burden_weeks}
                onSelectVisit={(v) => {
                  setSelectedVisit(v);
                  setSelectedProcedure(null);
                }}
                onSelectProcedure={(p, v) => {
                  setSelectedProcedure(p);
                  setSelectedVisit(v);
                }}
              />
            )}

            {currentTab === 'overview' && (
              <BurdenOverviewTab
                protocol={protocol}
                screenFailureRate={funnelData?.screen_failure_rate ?? 0}
                finalEligibleCount={funnelData?.final_eligible_count ?? 0}
                totalCohortSize={totalCohortSize}
                endOfStudyRetention={
                  retentionCurve.length > 0
                    ? retentionCurve[retentionCurve.length - 1]?.retained_percentage ?? null
                    : null
                }
              />
            )}

            {currentTab === 'benchmarks' && (
              <BenchmarkGrid
                benchmarks={benchmarks}
                disclaimer={benchmarksDisclaimer}
                error={benchmarksError}
                onRetry={onRetryBenchmarks}
                onUnauthorized={onUnauthorized}
                defaultNctId={protocol.nct_id}
                activeProtocol={protocol}
              />
            )}

            {currentTab === 'audit' && (
              <AuditTrailView 
                events={auditEvents}
                isLoading={auditLoading}
                error={auditError}
                onRetry={onRetryAudit}
                verificationStatus={auditVerification}
                patientScreenings={patientScreenings}
                verifyingScreeningId={verifyingScreeningId}
                screeningVerifyError={screeningVerifyError}
                onVerifyScreening={onVerifyScreening}
                patientInterests={patientInterests}
                userRole={user?.role}
                adminUsers={adminUsers}
                promotingUserId={promotingUserId}
                userPromoteError={userPromoteError}
                onPromoteUser={onPromoteUser}
              />
            )}
          </div>
        </div>
      </div>

      {/* Contextual Inspector Drawer */}
      {(selectedVisit || selectedProcedure) && (
        <div 
          className="fixed inset-0 bg-charcoal-950/40 backdrop-blur-2xs z-40 transition-opacity"
          onClick={() => {
            setSelectedVisit(null);
            setSelectedProcedure(null);
          }}
        />
      )}
      <ProtocolInspectorDrawer
        selectedVisit={selectedVisit}
        selectedProcedure={selectedProcedure}
        onClose={() => {
          setSelectedVisit(null);
          setSelectedProcedure(null);
        }}
      />

      {/* Export Feasibility Dossier Modal */}
      {showExportModal && (
        <div className="fixed inset-0 bg-charcoal-950/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-white border border-linen-300 max-w-xl w-full rounded-3xl shadow-2xl overflow-hidden space-y-4 animate-in fade-in zoom-in-95 duration-150">
            <div className="p-5 bg-charcoal-950 text-white flex items-center justify-between border-b border-charcoal-800">
              <div className="flex items-center space-x-2.5">
                <FileCheck2 className="h-5 w-5 text-terracotta-300" />
                <div>
                  <h3 className="font-serif font-bold text-sm">Trial Feasibility & Attrition Dossier</h3>
                  <p className="text-[11px] text-charcoal-400 font-mono">Executive Protocol Review Board Submission</p>
                </div>
              </div>
              <button 
                onClick={() => setShowExportModal(false)}
                className="text-charcoal-400 hover:text-white p-1 rounded-lg"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="p-6 space-y-4 text-xs text-charcoal-800">
              <div>
                <span className="text-[10px] font-mono text-charcoal-500 uppercase tracking-widest block">Study ID</span>
                <p className="font-bold text-sm text-charcoal-900">{protocol.protocol_id} — {protocol.title}</p>
              </div>

              <div className="p-4 bg-linen-50 rounded-2xl border border-linen-300 space-y-2 font-mono text-xs">
                <div className="flex justify-between border-b border-linen-200 pb-1">
                  <span className="text-charcoal-600">Composite Patient Burden Index:</span>
                  <strong className="text-charcoal-900">{protocol.burden.composite_pbi_score} / 100 ({protocol.burden.attrition_risk_tier})</strong>
                </div>
                <div className="flex justify-between border-b border-linen-200 pb-1">
                  <span className="text-charcoal-600">Projected Screen Failure:</span>
                  <strong className="text-terracotta-600">
                    {funnelData ? `${funnelData.screen_failure_rate}%` : 'Pending simulation'}
                  </strong>
                </div>
                <div className="flex justify-between border-b border-linen-200 pb-1">
                  <span className="text-charcoal-600">Eligible Candidate Pool:</span>
                  <strong className="text-sage-700">
                    {funnelData ? `${funnelData.final_eligible_count} / ${totalCohortSize} patients` : 'Pending simulation'}
                  </strong>
                </div>
                <div className="flex justify-between">
                  <span className="text-charcoal-600">Burden Risk Tier:</span>
                  <strong className="text-charcoal-900">{protocol.burden.attrition_risk_tier} Friction</strong>
                </div>
              </div>

              <p className="text-charcoal-600 text-[11px] leading-relaxed">
                This dossier compiles the schedule of assessments deconstruction, synthetic DuckDB funnel yields, applied amendments, and PBI analytics into a downloadable PDF or JSON snapshot.
              </p>

              <div className="pt-2 border-t border-linen-200 space-y-2">
                <span className="text-[10px] font-sans uppercase tracking-[0.12em] text-charcoal-500 block font-light">
                  Clinical Standards Interoperability Exports
                </span>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => void handleDownloadStandardExport('usdm')}
                    className="px-3 py-1.5 text-[11px] font-light rounded-full border border-linen-300 bg-linen-50 text-charcoal-700 hover:bg-linen-200 transition-colors cursor-pointer"
                  >
                    CDISC USDM (JSON)
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDownloadStandardExport('fhir')}
                    className="px-3 py-1.5 text-[11px] font-light rounded-full border border-linen-300 bg-linen-50 text-charcoal-700 hover:bg-linen-200 transition-colors cursor-pointer"
                  >
                    HL7 FHIR R4 (Bundle)
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDownloadStandardExport('odm')}
                    className="px-3 py-1.5 text-[11px] font-light rounded-full border border-linen-300 bg-linen-50 text-charcoal-700 hover:bg-linen-200 transition-colors cursor-pointer"
                  >
                    CDISC ODM (XML)
                  </button>
                </div>
              </div>

              {exportPdfError && (
                <div className="p-2.5 rounded-xl bg-red-50 border border-red-200 text-red-700 font-mono text-[11px]">
                  {exportPdfError}
                </div>
              )}
            </div>

            <div className="p-4 bg-linen-100 border-t border-linen-300 flex flex-wrap items-center justify-end gap-2">
              <button
                onClick={() => setShowExportModal(false)}
                className="px-4 py-2 text-xs font-medium rounded-full border border-linen-300 bg-white text-charcoal-700 hover:bg-linen-200 transition-colors cursor-pointer"
              >
                Close
              </button>
              <button
                type="button"
                onClick={handleDownloadJsonDossier}
                className="px-4 py-2 text-xs font-medium rounded-full border border-linen-300 bg-white text-charcoal-800 hover:bg-linen-200 flex items-center space-x-1.5 transition-colors cursor-pointer"
              >
                <Download className="h-3.5 w-3.5" />
                <span>JSON</span>
              </button>
              <button
                type="button"
                onClick={() => window.print()}
                className="px-4 py-2 text-xs font-medium rounded-full border border-linen-300 bg-white text-charcoal-800 hover:bg-linen-200 flex items-center space-x-1.5 transition-colors cursor-pointer"
              >
                <Printer className="h-3.5 w-3.5" />
                <span>Print</span>
              </button>
              <button
                type="button"
                disabled={exportPdfLoading}
                onClick={() => void handleDownloadPdfDossier()}
                className="px-5 py-2 text-xs font-semibold rounded-full bg-charcoal-900 text-white hover:bg-charcoal-800 disabled:opacity-50 shadow-sm flex items-center space-x-1.5 transition-colors cursor-pointer"
              >
                <Download className="h-3.5 w-3.5" />
                <span>{exportPdfLoading ? 'Generating PDF…' : 'Download PDF Dossier'}</span>
              </button>
            </div>
          </div>
        </div>
      )}
      {/* AI Protocol Amendment & Optimization Advisor Modal */}
      {showOptimizerModal && (
        <AIOptimizerModal
          isOpen={showOptimizerModal}
          onClose={() => setShowOptimizerModal(false)}
          protocol={protocol}
          onApplyAmendment={onApplyAmendment || (async () => {})}
          appliedAmendmentIds={appliedAmendmentIds}
          onUnauthorized={onUnauthorized}
        />
      )}
    </div>
  );
};
