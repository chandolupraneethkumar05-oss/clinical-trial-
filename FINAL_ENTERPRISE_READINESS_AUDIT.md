# ProtocolShield — Final Enterprise-Readiness Audit Report

**Repository:** `chandolupraneethkumar05-oss/clinical-trial-`  
**Branch / Base Commit Inspected:** `master` at `c7e1367`  
**Audit Date:** 2026-11-28  
**Scope:** Targeted reliability, clinical data provenance, PDF Unicode fidelity, Gemini failover/error handling, template upload validation, AI Agent voice manual-dispatch & UI refinement, deployment/security configuration review, regression testing, and live UI/accessibility verification.

---

## A. Initial Findings (Baseline Inspection at `c7e1367`)

### 1. Confirmed Issues Requiring Remediation
1. **Silent Clinical Fallbacks & Stale UI State (`LandingPage.tsx`)**:
   - The public overview loader fell back silently or populated fallback strings when backend telemetry was unavailable (`'eGFR < 60 mL/min'`, `'ECOG > 1'`, `'PS-ONC-2026-001'`, `'50 mL/min (Was 60)'`, hardcoded template summaries in Tour Step 1, `'52'`, `'12'`), risking presentation of static sample strings as live backend-derived clinical values.
   - Missing monotonic request sequencing (`overviewReqIdRef`) and missing `setOverview(null)` before manual Retry allowed stale responses or outdated metrics to linger during failed refreshes.
   - Structural payload validation (`isValidOverviewPayload`) was missing, allowing malformed payloads to render partial cards as valid.
2. **Template Provenance & Upload Reliability Gaps (`ProtocolUploadModal.tsx`, `routes_protocol.py`)**:
   - `ProtocolUploadModal.tsx` initialized/fell back to hardcoded built-in template metadata rather than treating `GET /api/v1/protocol/templates` strictly as the live backend source of truth with an explicit opt-in offline sample mode.
   - Dropping a non-PDF file into the drag-and-drop zone set `uploadError` without setting `uploadState = 'error'`, preventing the error banner from rendering prominently.
   - Upload cancellation (`AbortController`), 45-second timeout handling, duplicate-submit protection (`isSubmittingRef`), stale request guards (`activeReqIdRef`, `templatesReqIdRef`), and backend pre-parse guards (0-byte, tiny `<64`-byte, non-`%PDF` header, encrypted `doc.needs_pass`, zero-page, corrupt PDFs) were incomplete.
   - Protocol PDF persistence needed explicit transactional wrapping via `db_client.transaction()`.
3. **Lossy PDF Dossier Character Substitution (`routes_protocol.py`)**:
   - The Type1 Helvetica fallback mangled scientific symbols (`μ`, `≤`, `≥`, `±`, `°`, Greek characters, superscripts/subscripts) and lacked full `pymupdf.Story` + `DocumentWriter` HTML rendering with subsetted Unicode embedding (`doc.subset_fonts()`), while raw Win32 font `insert_text` aliased punctuation such as `(` and `-` via `ToUnicode` CMap.
4. **Decentralized Gemini Model Configuration & Opaque Failover (`config.py`, `assistant_engine.py`, `routes_assistant.py`, `pdf_parser.py`, `FloatingAIAgent.tsx`)**:
   - Gemini fallback model identifiers were scattered across modules rather than centralized in `Settings` (`config.py`).
   - Authentication errors (`401`/`403`) were not fast-failed before cycling through remaining fallback models.
   - Structured error classification (rate limits, quota exhaustion, unsupported model, timeout, network error, invalid/malformed voice JSON) and user-visible failover notices (`fallbackUsed`, `degradedNotice`, `modelUsed`) in the AI assistant UI needed standardization.
   - When `_try_gemini_semantic_extract` updated `structured_filters` in `pdf_parser.py`, `structured_criteria` (`CRIT-AGE`, `CRIT-ECOG`, `CRIT-EGFR`, `CRIT-CNS`) remained out of sync with the AI-extracted thresholds.
5. **Mobile Header Overflow (`LandingPage.tsx`)**:
   - Browser verification at `390×844` identified horizontal header overflow (`maxRight = 426.625px > 384px` body width) caused by oversized header logo typography and full `"Launch Studio"` button text on narrow screens.

### 2. Protections Already Present in Baseline (`c7e1367`)
- **Database Concurrency & Persistence (`duckdb_client.py`)**: `ThreadSafeDuckDBCursor` locking, transactional helper `.transaction()`, and fail-closed production handling on `IOException` file locks were already implemented.
- **CORS, Security Headers & Secret Guards (`main.py`, `config.py`)**: Security response headers, explicit CORS parsing, and strict production checks blocking weak `JWT_SECRET_KEY`, `DEBUG=true`, `ENABLE_DEMO_SEEDING=true`, `EXPOSE_DEV_RESET_TOKEN=true`, and wildcard `*` origins/proxies were already present.
- **CI/CD & Security Workflows (`.github/workflows/ci.yml`, `.github/workflows/security.yml`)**: Automated Python `compileall`, `ruff`, `pytest`, TypeScript `tsc`, `oxlint`, `vitest`, `vite build`, YAML validation, `pip-audit`, `bandit`, `npm audit`, and TruffleHog checks were already configured.

---

## B. Changes Made

| File | Root Cause Addressed | Summary of Modification & Rationale |
| :--- | :--- | :--- |
| [LandingPage.tsx](frontend/src/components/LandingPage.tsx) | Silent clinical fallbacks, stale telemetry responses, missing payload validation, and mobile `390×844` header overflow | Added `isValidOverviewPayload()`, monotonic `overviewReqIdRef`, `setOverview(null)` before Retry, explicit `LIVE BACKEND SNAPSHOT` / `SAMPLE PREVIEW (OFFLINE)` / `LOADING TELEMETRY…` provenance badges, removed hardcoded clinical thresholds/assessment counts (`'eGFR < 60 mL/min'`, `'ECOG > 1'`, `'PS-ONC-2026-001'`, `'50 mL/min (Was 60)'`, Tour Step 1 hardcoded list, `'52'`, `'12'`), marked Step 4 as `SAMPLE EXAMPLE ONLY`, and made header controls compact below `sm` (`"Studio"` on mobile via `<span className="hidden sm:inline">Launch </span>Studio`). |
| [ProtocolUploadModal.tsx](frontend/src/components/ProtocolUploadModal.tsx) | Fallback templates shown on backend failure, hidden drag-drop errors, duplicate submissions, hanging uploads | Started `templatesSource` as `'loading'`, displayed honest error/empty state with Retry and explicit opt-in `"Show Offline Sample Shortcuts (Demo Only)"`, fixed non-PDF drop to set `uploadState = 'error'`, added client-side 0-byte and size checks, duplicate-submit guard (`isSubmittingRef`), 45s timeout + `AbortController` cancel button, and `activeReqIdRef` / `templatesReqIdRef` stale guards. |
| [routes_protocol.py](backend/app/api/routes_protocol.py) | Lossy PDF text normalization, missing template source marker, partial PDF input validation, non-atomic persistence | Added `"source": "backend"` on templates response; enforced 0-byte (`400`), `<64`-byte (`400`), non-`%PDF` (`400`), `>25MB` (`413`), encrypted `doc.needs_pass` (`422`), zero-page (`422`), and corrupt (`422`) rejections; wrapped persistence in `with db_client.transaction() as conn:`; implemented Unicode dossier generation via `pymupdf.Story` + `DocumentWriter` + `html.escape()` + `doc.subset_fonts()` + `_normalize_unicode_pdf_text()` while preserving `_render_helvetica_fallback_pdf()` explicitly as fallback. |
| [config.py](backend/app/core/config.py) | Hardcoded/duplicated Gemini model fallback lists and missing centralized timeout/retry settings | Added centralized `GEMINI_FALLBACK_MODELS: list[str] = ["gemini-3.5-flash", "gemini-3.1-flash-lite"]`, `GEMINI_TIMEOUT_MS: int = 20000`, and `GEMINI_MAX_RETRIES: int = 3` validated with `parse_list_setting`. |
| [assistant_engine.py](backend/app/engine/assistant_engine.py) | Unbounded/opaque model fallback and silent voice JSON errors | Added `GeminiProviderError`, `get_gemini_model_candidates()`, `_classify_gemini_exception()` (fast-fail on `401`/`403`/`auth_invalid`), bounded backoff (`min(0.25 * (2 ** idx), 1.0)`), `primary_model`/`fallback_used`/`degraded_notice`/`error_category` metadata on `generate_chat_reply`, and strict JSON error raising (`GeminiProviderError("invalid_response", ..., 502)`) in `generate_voice_reply`. |
| [routes_assistant.py](backend/app/api/routes_assistant.py) | Voice endpoint masking provider failures as ambiguous responses | Caught `GeminiProviderError` in `assistant_voice_chat` to return the classified `exc.http_status` and `exc.public_message`. |
| [pdf_parser.py](backend/app/engine/pdf_parser.py) | Duplicated Gemini model list and stale `structured_criteria` after AI filter updates | Switched to centralized `get_gemini_model_candidates()` and synchronized `CRIT-AGE`, `CRIT-ECOG`, `CRIT-EGFR`, `CRIT-CNS` with `validation_status="AI_EXTRACTED"` when `_try_gemini_semantic_extract` updates `structured_filters`. |
| [FloatingAIAgent.tsx](frontend/src/components/FloatingAIAgent.tsx) | Opaque AI failover, Voice Mode auto-dispatching before manual Send, generic avatar UI | Stored `modelUsed`/`fallbackUsed`/`degradedNotice` with amber alert banner; stopped `SpeechRecognition.onend` and `MediaRecorder.onstop` from auto-sending so voice captures stage cleanly until manual **Send** click; upgraded avatar to bespoke ProtocolShield Shield+Pulse emblem (`bg-emerald-400` status jewel dot) and refined floating drawer/launcher UI. |
| [test_pdf_upload.py](backend/tests/test_pdf_upload.py) | Missing Unicode PDF, invalid file, and criteria sync regression coverage | Added `test_tnbc_dossier_pdf_preserves_unicode_and_ascii_punct`, `test_dossier_pdf_preserves_clinical_unicode_pagination_and_empty_optionals`, `test_dossier_pdf_explicit_helvetica_fallback_helper`, `test_upload_validates_empty_tiny_oversized_corrupt_and_password_protected_pdfs`, and `structured_criteria` sync assertions. |
| [test_assistant_and_roles.py](backend/tests/test_assistant_and_roles.py) | Missing mocked Gemini error-classification and voice failure tests | Added `test_gemini_fallback_error_classification_transparency_and_voice_errors` covering auth fast-fail, failover transparency, quota/rate-limit/timeout/malformed JSON handling without spending live quota. |
| [LandingPage.test.tsx](frontend/src/__tests__/LandingPage.test.tsx) | Missing invalid payload, empty template list, missing threshold, and Retry clearing tests | Expanded to 6 unit tests covering backend success, empty metadata, backend unavailable, invalid payload rejection, missing thresholds, and Retry stale state clearing. |
| [ProtocolUploadModal.test.tsx](frontend/src/__tests__/ProtocolUploadModal.test.tsx) *(new)* | Missing automated UI regression tests for upload modal states | Created 3 tests covering live backend templates + `source: 'backend'`, honest error/empty + explicit demo opt-in toggle, and non-PDF drop / 0-byte upload validation. |
| [FloatingAIAgent.test.tsx](frontend/src/__tests__/FloatingAIAgent.test.tsx) | Missing assertions for `degradedNotice` banner and manual voice Send dispatch | Updated and expanded to 6 tests covering `degradedNotice` rendering and verifying neither `SpeechRecognition` nor `MediaRecorder` auto-submits until **Send** is clicked. |
| [AppContract.test.tsx](frontend/src/__tests__/AppContract.test.tsx) | Lazy chunk async timing under strict `waitFor` | Adjusted `waitFor(..., { timeout: 5000 })` for reliable lazy-chunk verification (`4/4` tests passing). |

---

## C. Tests & Verification Summary

### 1. Backend Verification (Executed After Final Backend Edit)
- **`pip check`**: `No broken requirements found.` (Exit code `0`)
- **`python -m compileall`**: Exit code `0`
- **YAML validation (`render.yaml`, `.github/workflows/ci.yml`, `.github/workflows/security.yml`)**: `YAML OK` (Exit code `0`)
- **`pytest backend/tests`**: **133 passed in 107.71s** (`0` failed, `0` skipped)
  - Covers clinical dossier Unicode preservation (`μ`, `µ`, `≤`, `≥`, `±`, `°`, `²`, `⁹`, `₂`, `α`, `β`, `γ`, `Δ`, `—`, `→`, ASCII punctuation, multi-page pagination, optional empty fields, non-BMP `?` replacement), upload validation (0-byte, `<64`-byte, non-`%PDF`, `>25MB`, password-protected, corrupt PDF), `structured_criteria` sync, and mocked Gemini fallback/error classification (`401`/`403`, rate limit, quota, timeout, invalid JSON, full outage).
- **Live Server Integration Probe (`http://127.0.0.1:8000`)**:
  - Verified `/health` (`healthy`), `/ready` (`ready`), `GET /api/v1/protocol/templates` (`source=backend`), `GET /api/v1/system/public-overview` (`max_file_mb=25`), `GET /api/v1/assistant/status` (`mode=gemini`), TNBC simulation funnel (`123` eligible, `43` retained, `3` amendments), tamper-evident audit check (`True`), and live TNBC PDF export (`3810` bytes, Unicode preserved, zero `\u00b7`).
- **Static Security & Linting CLIs (`ruff`, `bandit`)**:
  - **NOT RUN locally** — neither `ruff` nor `bandit` is installed in the local `.venv`. Both remain enforced by GitHub Actions in [ci.yml](.github/workflows/ci.yml) and [security.yml](.github/workflows/security.yml).

### 2. Frontend Verification (Executed After Final Edit to `FloatingAIAgent.tsx`)
- **`npx tsc -b --noEmit`**: Exit code `0`
- **`oxlint`**: `0` warnings, `0` errors across 42 files
- **`vitest run`**: **12/12 test files passed, 41/41 tests passed in 8.87s** (`0` failed, `0` skipped)
- **`vite build`**: Production `dist/` bundle succeeded in `5.78s`
- **`npm audit --omit=dev --audit-level=high`**: `0` high/critical vulnerabilities

### 3. Live Browser, Responsive & Accessibility Verification (`http://localhost:5173`)
- **Desktop (`1440×900`) & Tablet (`768×1024`)**:
  - Zero horizontal overflow (`Desktop maxRight = 1434px`, `Tablet maxRight = 762px`).
  - Upload Modal displayed `Built-In Templates (Live Server Catalog)`, `max 25MB`, and loaded `PS-ONC-2026-002`.
  - Floating AI Agent verified live Studio query (`"What is ECOG?"`) via manual **Send** dispatch and Gemini failover (`gemini-3.1-flash-lite`, HTTP 200), custom Shield+Pulse avatar (`bg-emerald-400` status jewel dots), and refined drawer/launcher contrast with `0` console errors and `0` HTTP `>= 400` responses.
  - Keyboard `Tab` focus reached `ProtocolShield Home`, modals exposed `role="dialog"`, and `Escape` dismissed Visual Tour and Upload modals.
- **Mobile (`390×844` — Re-Verified After Header Fix)**:
  - `html` / `body` width = `384px`, horizontal overflow = `0` (`minLeft = 0px`, `maxRight = 384px`, `overflowing = []`, `bodyBoxAfterWheel.x = 0`).
  - Header controls cleanly fit inside 390px viewport (`ProtocolShield Home` right `170.0625px`, `Sign In` right `280.671875px`, `Launch Studio` right `372px`).
  - `0` console errors and `0` HTTP `>= 400` errors on reloaded mobile page.

---

## D. Remaining Issues, Architectural Boundaries & Operational Caveats

1. **Scanned / Image-Only PDFs Lack OCR (`pdf_parser.py`)**:
   - PDFs yielding `<120` characters of extractable digital text skip Gemini extraction and fall back to `heuristic_fallback`. No OCR engine (e.g., Tesseract) is installed or bundled; scanned image PDFs require pre-OCR before upload.
2. **Schedule-of-Assessments Table Scope Limit (`pdf_parser.py`)**:
   - Deterministic SoA extraction scans pages `1–60`, parses only the first `>=3`-column table encountered, and caps parsed visits at `20`. Multi-page SoA schedules spanning multiple split tables across pages are not merged automatically.
3. **Production CORS & Email Configuration Warnings vs. Hard Failure (`config.py`)**:
   - `validate_production_secrets()` fails fast on insecure `JWT_SECRET_KEY`, `DEBUG=true`, `ENABLE_DEMO_SEEDING=true`, `EXPOSE_DEV_RESET_TOKEN=true`, and wildcard `*` origins/proxies. However, missing `EMAIL_PROVIDER` or default localhost CORS values (when `FRONTEND_URL` is omitted) emit startup warnings rather than blocking boot; `forgot-password` returns HTTP `503` until `EMAIL_PROVIDER` and SMTP/Resend secrets are configured.
4. **Render Deployment Cost & Single-Worker Constraint (`render.yaml`)**:
   - `render.yaml` specifies `plan: starter` and a persistent `disk` (`sizeGB: 5` mounted at `/var/data`) alongside `--workers 1` / `WEB_CONCURRENCY=1`. Because Render Free Web Services do not support persistent disks (which would lose DuckDB accounts, uploaded protocols, and SHA-256 audit logs across restarts), keeping persistent storage on Render incurs Render `starter` + 5GB disk billing rather than free-tier hosting.
5. **Local CLI Scanners Not Run Locally**:
   - `ruff` and `bandit` were **NOT RUN** locally because they are absent from `.venv`; they run automatically in GitHub Actions upon remote CI execution.
6. **Clinical & Regulatory Scope Boundary**:
   - The bundled cohort (`10,000` patient records) is synthetic feasibility data, not clinical EHR/EDC data. No claim of HIPAA/GDPR certification, 21 CFR Part 11 validation, or regulatory SaMD approval is made.

---

## E. Production Readiness Assessment

| Pillar | Status | Assessment |
| :--- | :--- | :--- |
| **Code Quality** | **Ready (Local)** | `tsc -b --noEmit`, `oxlint` (42 files, 0 warnings), `pip check`, `compileall`, `pytest` (133/133), and `vitest` (41/41) all pass after final edits. Run CI (`ruff` + `bandit`) on GitHub before deployment. |
| **Reliability** | **Good with Known Bounds** | Centralized Gemini model chain, auth fast-fail, bounded backoff, strict voice JSON errors, upload size/format/encryption validation, transactional DuckDB writes, and stale UI request guards are verified. Image-only PDFs (no OCR) and multi-table SoA merging remain out of scope. |
| **Security** | **Hardened for App Layer** | Production secret checks block weak JWT keys, debug flags, dev token leaks, and wildcard CORS/proxies; `npm audit --omit=dev --audit-level=high` reports 0 vulnerabilities; no secrets logged. Enforce `FRONTEND_URL` and `EMAIL_PROVIDER` env vars in production deployment settings. |
| **Data Integrity** | **Verified** | Clinical fallback defaults are removed or explicitly labeled as `SAMPLE PREVIEW (OFFLINE)` / `SAMPLE EXAMPLE ONLY`; PDF dossiers preserve Greek, micro, operator, super/subscript symbols via subsetted fonts; AI-extracted thresholds synchronize `structured_criteria`. |
| **Deployment** | **Ready Pending Cloud Provisioning** | `render.yaml` and `vite build` are valid and tested locally, configured for `--workers 1` DuckDB safety with persistent disk (`/var/data`). Actual cloud deployment on Render (`starter` plan + 5GB disk billing) has not been executed in this audit. |
| **UX & Accessibility** | **Verified** | Verified cleanly across Desktop (`1440×900`), Tablet (`768×1024`), and Mobile (`390×844`) with zero horizontal overflow, clean keyboard `Tab` focus, `role="dialog"`, `Escape` modal dismissal, and transparent AI failover notices. |
| **Operations** | **Needs Pre-Launch Env Checks** | Before going live, verify Render environment secrets (`JWT_SECRET_KEY`, `FRONTEND_URL`, `EMAIL_PROVIDER`, `SMTP_*` / `RESEND_*`, `GEMINI_API_KEY`), test a registered `forgot-password` email delivery end-to-end, and confirm persistent disk backups/retention policy. |
