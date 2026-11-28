# ProtocolShield — Final Clinical Extraction Accuracy & Screening Safety Audit Report

**Repository:** `chandolupraneethkumar05-oss/clinical-trial-`  
**Audit Scope:** Clinical Trial Protocol PDF Extraction, Structured Eligibility Models, Cohort Filtering, Individual Patient Screening, Provenance Metadata, Investigator Criterion Verification Workflow, and UI Transparency  
**Date:** 2026-11-28  

---

## 1. Executive Summary

This remediation audited and eliminated silent clinical eligibility defaults across the ProtocolShield backend PDF ingestion pipeline, Pydantic models, DuckDB cohort simulator, AI optimizer, patient screening endpoints, and React/TypeScript UI.

Prior to remediation, omitted thresholds in uploaded PDFs or filter models could be silently populated with synthetic oncology values (`min_egfr = 60.0` or `50.0`, `max_ecog = 1`, `min_age = 18`, blanket CNS/autoimmune exclusions, generic NSCLC stages, generic inclusion/exclusion text rules, and fallback Schedule of Assessments visits). After remediation, **missing or unreadable protocol rules remain explicitly unspecified/unextracted** (`None` / `UNEXTRACTED` / `NEEDS_REVIEW`), conflicting thresholds across sections are flagged `AMBIGUOUS` rather than resolved silently, AI-assisted extractions are marked `AI_EXTRACTED` / `NEEDS_REVIEW` without fabricated confidence, and unverified/incomplete protocols cannot produce an authoritative `ELIGIBLE` determination until reviewed and confirmed by an investigator or administrator.

> **Clinical & Regulatory Notice:** ProtocolShield is an engineering feasibility and screening decision-support tool. Automated PDF parsing, synthetic cohort filtering, and rules evaluation do not constitute medical diagnosis, clinical validation, or regulatory compliance certification (FDA 21 CFR Part 11 / HIPAA). Qualified clinical investigators must review and verify source protocol criteria and patient chart data before clinical enrollment decisions.

---

## 2. Root Causes Identified & Remediated

| # | Area | Pre-Remediation Hazard | Remediation Applied |
|---|---|---|---|
| 1 | **`CohortFilterCriteria` (`backend/app/models/patient.py`)** | Contained 15 non-null oncology defaults (`min_age=18`, `max_age=80`, `min_egfr=50.0`, `max_ecog=1`, `allowed_stages=["Stage IIIB", "Stage IV"]`, `min_anc=1500.0`, etc.). Any uploaded protocol omitting those keys silently inherited invented screening filters. | All clinical threshold fields changed to `Optional[...] = None` (keeping `alt_uln_reference = 56.0` strictly as a denominator constant only applied when `max_alt_multiplier` is provided). |
| 2 | **`ProtocolPDFParser` (`backend/app/engine/pdf_parser.py`)** | Inserted fallback `min_egfr=60.0`, `max_ecog=1`, `min_age=18`, 5 generic inclusion rules, 3 generic exclusion rules, generic NSCLC stage lists, `min_prior_lines` guesses, unconditional autoimmune/CNS exclusions, `"egfr"` renal string false-positive `target_biomarker_egfr_negative`, fallback `200` enrollment / `52` weeks, and 7 fallback visits (`_get_fallback_visits`). Gemini prompt also restricted `min_age` to `>= 18`. | Eliminated all invented clinical defaults and `_get_fallback_visits()`. Added page-by-page line tracking (`source_page`, verbatim `source_text`), candidate conflict detection (`AMBIGUOUS`), scanned/image-only detection (`ocr_required`), corrupt/empty PDF detection (`extraction_failed`), partial extraction tracking (`partial_extraction`), fixed `"brain metastases"` and TNBC `(ER-, PR-, HER2-)` regexes, fixed multi-line evidence page lookup (`fallback_pattern`), and updated Gemini bounds (`0..120` for age, no auto `vitals` procedure fabrication, `extraction_confidence=None`). |
| 3 | **Protocol Data Model (`backend/app/models/protocol.py`)** | Lacked criterion-level provenance fields (`source_type`, `source_page`, `source_text`, `extraction_method`, `review_status`, `conflict_details`, verifier metadata) and protocol review summary flags; defaulted `phase`, `indication`, `study_duration_weeks=52`, `target_enrollment=200`. | Extended `StructuredCriterion` and `ProtocolEligibilityCriteria` with full provenance/review/conflict tracking (`extraction_confidence: Optional[float] = None`), removed hardcoded `52`/`200` defaults, and added `Unspecified` / nullable metadata fields. |
| 4 | **Cohort SQL & Optimizer (`cohort_simulator.py`, `eligibility.py`, `optimizer_engine.py`)** | Screening assumed non-null criteria across all domains; optimizer `AMD-01` and `AMD-03` defaulted missing `min_egfr` to `60.0` or assumed CNS flags; cohort SQL filtered on inherited defaults. | Updated `evaluate_patient_against_criteria` and `CohortSimulationEngine` to evaluate strictly specified domains (`None` skipped in SQL; `WHERE 1 = 1` if empty), updated `AMD-01`/`AMD-03`/`apply_amendment_to_protocol` to check explicit presence and update criterion metadata without inventing defaults. |
| 5 | **Protocol Upload, Verification & Export (`routes_protocol.py`)** | No endpoint existed for doctors/admins to confirm, resolve, or edit extracted criteria; legacy DuckDB protocols lacked normalization; PDF dossier export printed `None Weeks` or threw `TypeError` when duration/visits were absent. | Added `normalize_uploaded_protocol_record()` (marks unprovenanced legacy records `UNKNOWN` / `NEEDS_REVIEW`), tagged canonical templates `SYNTHETIC_DEMO` / `synthetic_demo`, added RBAC-protected `POST /api/v1/protocol/{protocol_id}/criteria/verify` with audit logging (`PROTOCOL_CRITERIA_VERIFIED`), and made PyMuPDF Story + Helvetica fallback export null-safe. |
| 6 | **Patient Screening API (`routes_patient.py`)** | Calculated numeric scores even on conflicting/unextracted/incomplete evaluations, lacked protocol-level unverified/conflict gates in `TrialMatchResult`, defaulted `pbi_score: 55.0` / `total_clinic_hours: 72.0` when `burden` was absent, and omitted `normalize_uploaded_protocol_record()` inside `_evaluate_portfolio`. | Added `evaluation_state` (`ELIGIBLE \| INELIGIBLE \| NEEDS_REVIEW \| INSUFFICIENT_INFORMATION`), nullable `match_score_pct`, `protocol_source_type`, `has_unverified_protocol_criteria`, `has_conflicting_protocol_criteria`, `protocol_review_warnings`, per-criterion provenance (`source_type`, `source_page`, `source_text`, `review_status`, `conflict_details`), and surfaced `CONFLICT` criteria directly in `criteria_breakdown`. Enforced that confirmed failures always yield `NOT_ELIGIBLE` / `INELIGIBLE`, while failed/OCR/conflicting/unverified/incomplete cases yield `REQUIRES_REVIEW` with `match_score_pct=None`. |
| 7 | **Frontend Provenance & Review UI (`StudioWorkspace.tsx`, `WhatIfSensitivityConsole.tsx`, `ProtocolUploadModal.tsx`, `PatientPortal.tsx`, `BurdenOverviewTab.tsx`, `types/protocol.ts`, `App.tsx`)** | Rendered green checkmarks on failed/incomplete uploads, hid omitted filters or displayed fake baseline values (`Protocol baseline: 50`, `ECOG <= 1`), lacked criterion provenance and doctor verification controls, and didn't surface null `match_score_pct` / protocol conflict warnings in Patient Portal. | Added honest status banners (`OCR Required`, `Extraction Failed`, `Conflicting Eligibility Criteria Detected`, `Human Review Required`, `Investigator-Verified Eligibility Criteria`), explicit `Not specified / Unknown` filter cells, `Not specified in protocol (exploratory counterfactual)` console labels, inline doctor/admin `Review & Verify Criteria` editor wired to `/criteria/verify`, null-safe duration/enrollment displays, and `Incomplete — Review Pending` + protocol conflict warnings in `PatientPortal`. |

---

## 3. Provenance & Verification Design

- **`source_type` values:** `PDF_EXTRACTED`, `AI_EXTRACTED`, `HUMAN_VERIFIED`, `SYNTHETIC_DEMO`, `UNKNOWN`
- **`review_status` values:** `VERIFIED`, `NEEDS_REVIEW`, `UNEXTRACTED`, `AMBIGUOUS`
- **`extraction_status` values:** `extracted`, `gemini_structured`, `partial_extraction`, `ocr_required`, `extraction_failed`, `human_verified`, `synthetic_demo`, `heuristic_fallback`
- **`evaluation_state` values:** `ELIGIBLE`, `INELIGIBLE`, `NEEDS_REVIEW`, `INSUFFICIENT_INFORMATION`
- **Canonical Reference Templates:** `PS-ONC-2026-001`, `PS-ONC-2026-002`, and `PS-ONC-2026-003` remain available for demonstration and what-if simulations with `source_type="SYNTHETIC_DEMO"` and `extraction_status="synthetic_demo"`.
- **Legacy DuckDB Migration Safety:** Stored rows in `uploaded_protocols` missing `criteria` provenance deserialize via `normalize_uploaded_protocol_record()` with `source_type="UNKNOWN"` and `review_status="NEEDS_REVIEW"` — never automatically upgraded to `HUMAN_VERIFIED`.

---

## 4. OCR & Scanned PDF Capability Status

- Tesseract binary and `pytesseract` are **not installed** in the current runtime environment (`tesseract: None`), and no heavy external OCR dependency was added.
- When an image-only or scanned PDF without an extractable text layer is uploaded (`len(stripped_text) == 0` or `< 80` characters alongside page images), `ProtocolPDFParser` classifies `extraction_status="ocr_required"`, returns empty `visits` and `structured_filters={}`, flags `has_unverified_criteria=True`, and instructs the investigator in the UI/upload dialog that OCR or manual criteria entry is required.

---

## 5. Modified & Added Files

### Backend
- `backend/app/models/protocol.py` — Criterion & protocol provenance/review/conflict schemas; removed fake metadata defaults
- `backend/app/models/patient.py` — Nullable `CohortFilterCriteria` without invented defaults
- `backend/app/engine/pdf_parser.py` — Deterministic provenance, page-number attribution, conflict detection, OCR/failed states, zero invented defaults, updated Gemini fallback bounds (`0..120`, `temperature=0.0`)
- `backend/app/engine/eligibility.py` — Evaluates only explicitly specified protocol criteria
- `backend/app/engine/cohort_simulator.py` — Dynamic DuckDB SQL predicate generation skipping unspecified `None` filters; null-safe opportunity hints
- `backend/app/engine/optimizer_engine.py` — Preserves omitted filters in `AMD-01`/`AMD-03` and updates criterion provenance metadata
- `backend/app/api/routes_protocol.py` — Synthetic template provenance tagging, legacy DuckDB normalization helper, `POST /api/v1/protocol/{protocol_id}/criteria/verify` with RBAC + SHA-256 audit logging, null-safe PDF dossier export
- `backend/app/api/routes_patient.py` — Protocol-level safety gates (`ocr_required`, `extraction_failed`, conflicts, AI-unverified rules), `evaluation_state`, nullable `match_score_pct`, criterion provenance forwarding, null-safe burden summary

### Frontend
- `frontend/src/types/protocol.ts` — Updated `StructuredCriterion`, `ClinicalProtocol`, `extraction_status`, and nullable metadata types
- `frontend/src/App.tsx` — Passed `onProtocolUpdated={handleProtocolLoaded}` into `StudioWorkspace`
- `frontend/src/components/StudioWorkspace.tsx` — Extraction/conflict/human-verified status banners, `Not specified / Unknown` filters, criterion provenance inspector, and doctor/admin `Review & Verify Criteria` workflow
- `frontend/src/components/ProtocolUploadModal.tsx` — Honest amber/red notices for `ocr_required`, `extraction_failed`, `partial_extraction`, `gemini_structured`, and conflicts
- `frontend/src/components/WhatIfSensitivityConsole.tsx` — Distinguishes explicit protocol baselines from unspecified exploratory counterfactual sliders
- `frontend/src/components/BurdenOverviewTab.tsx` — Null-safe `study_duration_weeks` formatting
- `frontend/src/components/PatientPortal.tsx` — `Incomplete — Review Pending` score pill when `match_score_pct` is `null`, `SYNTHETIC DEMO PROTOCOL` indicator, protocol review/conflict alert banners, and per-criterion provenance display

### Test Suites
- `backend/tests/test_clinical_extraction_safety.py` *(new)* — 9 targeted regression & E2E tests (missing criteria, renal eGFR vs EGFR mutation separation, conflicting cutoffs, scanned `ocr_required` PDF, multi-page `source_page` attribution, `CohortFilterCriteria` null safety, mandatory failure vs high score & AI-unverified gate, legacy DuckDB normalization, and full `/upload -> /screen -> /criteria/verify -> /audit/logs -> /export-dossier` lifecycle)
- `backend/tests/test_pdf_upload.py` — Updated `test_pdf_parser_fallback_on_corrupt` and `test_pdf_parser_uses_gemini_semantic_extraction_when_non_tabular` for honest no-fallback & AI provenance checks, plus DB cleanup in upload validation test
- `backend/tests/test_clinical_consistency.py` — Updated `test_missing_optional_fields_never_invent_defaults_or_misleading_labels` for nullable `study_duration_weeks` and `match_score_pct is None`
- `backend/tests/test_security_rbac.py` — Scoped blanket stage/ALT/CNS checks so unverified minimal uploaded protocols without those clauses are not assumed to invent them
- `frontend/src/__tests__/StudioWorkspace.test.tsx` *(new)* — Tests `Not specified / Unknown` display, conflict warnings, and doctor `/criteria/verify` flow
- `frontend/src/__tests__/ProtocolUploadModal.test.tsx` — Added OCR warning flash test
- `frontend/src/__tests__/WhatIfSensitivityConsole.test.tsx` — Added unspecified baseline counterfactual label test
- `frontend/src/__tests__/PatientPortal.test.tsx` — Added `Incomplete — Review Pending` & protocol conflict warning test

---

## 6. Verification Results (Post-Final-Edit)

- **Python Environment & Bytecode Compilation:**
  - `python -m pip check` -> `No broken requirements found.`
  - `python -m compileall -q backend/app` -> exit `0`
- **Backend Automated Tests:**
  - `pytest backend/tests -v --tb=short` -> **`142 passed` (`0` failed, `0` skipped) in 90.73s**
- **Frontend Static Analysis, Tests & Production Build:**
  - `npx tsc -b --noEmit` -> exit `0`
  - `npx oxlint` -> **`0` warnings, `0` errors** across `43` files
  - `npm test` (`vitest run`) -> **`13` test files passed, `46` tests passed**
  - `npm run build` (`tsc -b && vite build`) -> succeeded (`dist/` emitted in `19.89s`)
- **Live Browser E2E Check (`http://localhost:5173` + `http://127.0.0.1:8000`):**
  - Signed in as `doctor` (`elena.vance@novartis.com`), uploaded a conflicting PDF (`PS-EXT-CONFLICT-2026-3C23`), verified conflict banner & `Not specified / Unknown` filter cells + exploratory counterfactual labels, resolved eGFR to `45 mL/min` via `Review & Verify Criteria` -> `HUMAN-VERIFIED` (`5/5 verified`), verified `390x844` mobile layout without horizontal overflow, signed out, signed in as `patient` (`john.miller@patient.org`), and confirmed partial patient screening rendered `Incomplete — Review Pending` and `Requires Investigator Review` across all evaluated protocols with `0` console errors.
- **Git Working Tree Integrity:**
  - Confirmed via `git status -s`: all changes remain local and uncommitted; no commits, merges, tags, pushes, or repository settings modifications were performed.
