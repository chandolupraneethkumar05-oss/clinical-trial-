"""
ProtocolShield PDF Parser Engine
Extracts Schedule of Assessments and Eligibility Criteria from clinical trial protocol PDFs.
Uses PyMuPDF (fitz) for robust text extraction with keyword-driven SoA detection.
Falls back gracefully to canonical NSCLC defaults when extraction yields sparse data.
"""
from __future__ import annotations
import hashlib
import io
import json
import logging
import re
import uuid
from typing import Any, Optional
from datetime import datetime

try:
    import pymupdf as fitz
    PYMUPDF_AVAILABLE = True
except ImportError:
    try:
        import fitz
        PYMUPDF_AVAILABLE = True
    except ImportError:
        PYMUPDF_AVAILABLE = False

try:
    import pdfplumber
    PDFPLUMBER_AVAILABLE = True
except ImportError:
    PDFPLUMBER_AVAILABLE = False

from app.models.protocol import ClinicalTrialProtocol, ProtocolEligibilityCriteria, StructuredCriterion
from app.models.burden import ProtocolVisit, AssessmentProcedure, InvasivenessTier
from app.engine.burden_scorer import burden_engine, STANDARD_PROCEDURE_CATALOG

logger = logging.getLogger(__name__)


# ── Keyword → Catalog Procedure Mapping ─────────────────────────────────────
PROCEDURE_KEYWORD_MAP: dict[str, list[str]] = {
    "vitals": [
        "vital signs", "vitals", "blood pressure", "bp", "heart rate", "hr",
        "temperature", "weight", "height", "body weight", "pulse oximetry"
    ],
    "ecg": [
        "ecg", "ekg", "electrocardiogram", "12-lead", "12 lead", "cardiac monitoring"
    ],
    "safety_labs": [
        "hematology", "chemistry panel", "blood count", "cbc", "cmp", "lfts",
        "liver function", "renal function", "urinalysis", "serum chemistry",
        "clinical labs", "clinical laboratory", "safety labs", "laboratory"
    ],
    "pk_serial": [
        "pharmacokinetic", "pk sample", "pk blood", "pk draw", "dense pk",
        "pk profile", "serial pk", "sparse pk", "plasma sample", "drug level"
    ],
    "iv_infusion": [
        "infusion", "intravenous", "iv administration", "study drug", "investigational",
        "treatment administration", "drug administration", "dosing visit", "cycle day 1"
    ],
    "ct_scan": [
        "ct scan", "computed tomography", "ctscan", "ct/pet", "pet/ct", "pet scan",
        "recist", "tumor assessment", "disease assessment", "radiographic assessment",
        "ct chest", "ct abdomen", "ct pelvis"
    ],
    "brain_mri": [
        "brain mri", "mri brain", "cranial mri", "cns imaging", "mri scan",
        "magnetic resonance", "gadolinium"
    ],
    "tumor_biopsy": [
        "biopsy", "tumor biopsy", "tissue collection", "core needle biopsy",
        "fresh biopsy", "archival tissue", "liquid biopsy", "ctdna", "circulating tumor"
    ],
    "bone_marrow_biopsy": [
        "bone marrow biopsy", "bone marrow aspirate", "bmb", "bone marrow"
    ],
    "pro_survey": [
        "pro", "patient-reported outcome", "questionnaire", "quality of life",
        "qol", "fact-", "eortc", "sf-36", "bpi", "pgic", "symptom assessment",
        "patient diary", "patient survey"
    ],
}

# Visit name patterns to identify clinical visit rows
VISIT_HEADER_PATTERNS = [
    r"cycle\s*\d+\s*day\s*\d+",
    r"c\d+\s*d\d+",
    r"week\s*[-–]?\s*\d+",
    r"visit\s*[-–]?\s*\d+",
    r"screening",
    r"baseline",
    r"end\s+of\s+treatment",
    r"follow[-\s]+up",
    r"eot",
    r"eos",
]

# Eligibility section identifiers
INCLUSION_HEADERS = [
    "inclusion criteria", "inclusion/exclusion", "eligibility criteria",
    "key inclusion", "major inclusion"
]
EXCLUSION_HEADERS = [
    "exclusion criteria", "key exclusion", "major exclusion",
    "non-eligibility"
]
SOA_HEADERS = [
    "schedule of assessments", "schedule of events", "schedule of activities",
    "assessment schedule", "study procedures", "soa", "soe",
    "section 4", "section 5", "section 6"
]


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _detect_procedures_in_line(line: str) -> list[str]:
    """Returns list of catalog keys that match the given text line."""
    normalized = _normalize(line)
    found = []
    for catalog_key, keywords in PROCEDURE_KEYWORD_MAP.items():
        for kw in keywords:
            if kw in normalized:
                if catalog_key not in found:
                    found.append(catalog_key)
                break
    return found


def _extract_egfr(text: str) -> Optional[float]:
    """Extracts explicit eGFR / CrCl threshold from eligibility text, or None if unspecified."""
    matches = _extract_egfr_candidates(text)
    if not matches:
        return None
    distinct = sorted({m[0] for m in matches})
    if len(distinct) > 1:
        return None
    return distinct[0]


def _extract_egfr_candidates(text: str) -> list[tuple[float, str, str]]:
    """Returns list of (value, comparator_note, matched_snippet) for explicit renal thresholds."""
    results: list[tuple[float, str, str]] = []
    seen_vals: list[tuple[float, str]] = []
    include_patterns = [
        (r"(?:e?gfr|creatinine\s+clearance|clcr|crcl)\s*(?:\([^)]*\))?\s*(?:of\s+)?(?:[≥>]=?|at\s+least)\s*(\d+(?:\.\d+)?)", ">="),
        (r"(?:e?gfr|creatinine\s+clearance|clcr|crcl)\s*(?:\([^)]*\))?\s*(?:<=|<|below|under)\s*(\d+(?:\.\d+)?)", "excl_<"),
    ]
    for pat, comp in include_patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            val = float(m.group(1))
            if 10.0 <= val <= 200.0:
                snippet = text[max(0, m.start() - 20):min(len(text), m.end() + 30)].strip()
                key = (val, comp)
                if key not in seen_vals:
                    seen_vals.append(key)
                    results.append((val, comp, snippet))
    return results


def _extract_ecog(text: str) -> Optional[int]:
    """Extracts explicit ECOG PS threshold from eligibility text, or None if unspecified."""
    matches = _extract_ecog_candidates(text)
    if not matches:
        return None
    distinct = sorted({m[0] for m in matches})
    if len(distinct) > 1:
        return None
    return distinct[0]


def _extract_ecog_candidates(text: str, excl_text: str = "") -> list[tuple[int, str, str]]:
    """Returns list of (max_ecog, method_note, matched_snippet) without fabricating defaults."""
    candidates: list[tuple[int, str, str]] = []
    range_pat = r"ecog\s*(?:ps|performance\s+status)?\s*(?:score\s+)?(?:of\s+)?0\s*(?:,|[-–]|to|or)\s*(?:1\s*(?:,|or)\s*)?([0-4])\b"
    le_pat = r"(?:ecog(?:\s+(?:ps|performance\s+status))?|performance\s+status)\s*(?:[≤<]=?)\s*([0-4])\b"
    # Prevent "ECOG performance status of 0 or 1" from matching "of 0" separately
    eq_pat = r"ecog\s*(?:ps|performance\s+status)?\s*(?:score\s+)?(?:of\s+|=\s*)([0-4])\b(?!\s*(?:,|[-–]|to|or)\s*[0-4])"
    kps_pat = r"karnofsky.*?(?:[≥>]=?)\s*(\d{2,3})\b"

    for pat, note in ((range_pat, "explicit"), (le_pat, "explicit"), (eq_pat, "explicit")):
        for m in re.finditer(pat, text, re.IGNORECASE):
            val = int(m.group(1))
            if 0 <= val <= 4:
                snippet = text[max(0, m.start() - 15):min(len(text), m.end() + 25)].strip()
                if not any(existing[0] == val and existing[1] == note for existing in candidates):
                    candidates.append((val, note, snippet))

    if excl_text:
        excl_ge_pat = r"(?:ecog(?:\s+(?:ps|performance\s+status))?|performance\s+status)\s*(?:score\s+)?(?:[≥>]=?|at\s+least)\s*([1-4])\b"
        for m in re.finditer(excl_ge_pat, excl_text, re.IGNORECASE):
            val = int(m.group(1)) - 1
            if 0 <= val <= 4:
                snippet = excl_text[max(0, m.start() - 15):min(len(excl_text), m.end() + 25)].strip()
                if not any(existing[0] == val for existing in candidates):
                    candidates.append((val, "explicit", snippet))

    if not candidates:
        for m in re.finditer(kps_pat, text, re.IGNORECASE):
            kps = int(m.group(1))
            approx_ecog = 1 if kps >= 70 else 2
            snippet = text[max(0, m.start() - 15):min(len(text), m.end() + 25)].strip()
            candidates.append((approx_ecog, "karnofsky_proxy", snippet))
    return candidates


def _extract_age_range(text: str) -> tuple[Optional[int], Optional[int]]:
    """Extracts explicit min/max age from eligibility text; never invents age 18 when unspecified."""
    min_vals, max_vals = _extract_age_candidates(text)
    min_age = min_vals[0][0] if len({v[0] for v in min_vals}) == 1 else None
    max_age = max_vals[0][0] if len({v[0] for v in max_vals}) == 1 else None
    return min_age, max_age


def _extract_age_candidates(text: str) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """Returns (min_age_matches, max_age_matches) as tuples of (value, snippet)."""
    min_matches: list[tuple[int, str]] = []
    max_matches: list[tuple[int, str]] = []

    range_pats = [
        r"(?:age|aged)\s*(?:of\s+)?(\d{1,3})\s*(?:to|[-–])\s*(\d{1,3})\s*(?:years?|yrs?)?",
        r"(?:age|aged)\s*[≥>]=?\s*(\d{1,3})\s*(?:years?|yrs?)?\s*(?:and|to)\s*[≤<]=?\s*(\d{1,3})\s*(?:years?|yrs?)?",
    ]
    for pat in range_pats:
        for m in re.finditer(pat, text, re.IGNORECASE):
            lo, hi = int(m.group(1)), int(m.group(2))
            snip = text[max(0, m.start() - 10):min(len(text), m.end() + 20)].strip()
            if 0 <= lo <= 120 and not any(v[0] == lo for v in min_matches):
                min_matches.append((lo, snip))
            if 0 <= hi <= 120 and not any(v[0] == hi for v in max_matches):
                max_matches.append((hi, snip))

    min_only_pats = [
        r"(?:age|aged)\s*(?:[≥>]=?|at\s+least|minimum\s+of)\s*(\d{1,3})\b",
        r"at\s+least\s+(\d{1,3})\s+(?:years?|yrs?)\s+of\s+age",
        r"(\d{1,3})\s*(?:years?|yrs?)\s*(?:of\s+age\s+)?or\s+older",
    ]
    for pat in min_only_pats:
        for m in re.finditer(pat, text, re.IGNORECASE):
            val = int(m.group(1))
            snip = text[max(0, m.start() - 10):min(len(text), m.end() + 20)].strip()
            if 0 <= val <= 120 and not any(v[0] == val for v in min_matches):
                min_matches.append((val, snip))

    max_only_pats = [
        r"(?:age|aged|and)\s*(?:[≤<]=?)\s*(\d{1,3})\s*(?:years?|yrs?)?",
        r"(\d{1,3})\s*(?:years?|yrs?)\s*(?:of\s+age\s+)?or\s+younger",
    ]
    for pat in max_only_pats:
        for m in re.finditer(pat, text, re.IGNORECASE):
            val = int(m.group(1))
            snip = text[max(0, m.start() - 10):min(len(text), m.end() + 20)].strip()
            if 0 <= val <= 120 and not any(v[0] == val for v in max_matches):
                max_matches.append((val, snip))

    return min_matches, max_matches


def _infer_week_number(label: str, fallback_week: int) -> int:
    """Extracts canonical study week number from a visit header string."""
    norm = _normalize(label)
    if "screening" in norm or "baseline" in norm:
        return -2 if "screening" in norm else 0
    week_match = re.search(r"week\s*([-–]?\d+)", norm)
    if week_match:
        return int(week_match.group(1).replace("–", "-"))
    cycle_match = re.search(r"c(\d+)\s*d(\d+)", norm)
    if cycle_match:
        cycle_num = int(cycle_match.group(1))
        day_num = int(cycle_match.group(2))
        return (cycle_num - 1) * 3 + max(0, (day_num - 1) // 7)
    visit_num_match = re.search(r"visit\s*[-–]?\s*(\d+)", norm)
    if visit_num_match:
        return (int(visit_num_match.group(1)) - 1) * 3
    if "eot" in norm or "end of treatment" in norm:
        return max(fallback_week + 4, 24)
    return fallback_week + 3


def _cell_is_marked(cell: Optional[str]) -> bool:
    """Returns True when a Schedule-of-Assessments table cell marks a scheduled procedure."""
    if not cell:
        return False
    cleaned = re.sub(r"\s+", " ", cell).strip().lower()
    if not cleaned or cleaned in {"-", "—", "–", "no", "n/a", "na", "0"}:
        return False
    return cleaned in {"x", "✓", "✔", "yes", "y", "•", "●", "1", "[x]"} or cleaned.startswith(("x ", "x/", "✓"))


class ProtocolPDFParser:
    """
    Extracts ClinicalTrialProtocol data from raw PDF bytes using PyMuPDF text extraction
    plus pdfplumber structured SoA table detection.
    Preserves exact document provenance, page numbers, conflicts, and unextracted/OCR states
    without silently fabricating clinical eligibility criteria.
    """

    def parse(self, file_bytes: bytes, filename: str) -> ClinicalTrialProtocol:
        if not PYMUPDF_AVAILABLE:
            return self._unextracted_protocol(
                filename,
                status="extraction_failed",
                page_count=0,
                reason="PyMuPDF PDF engine is unavailable on this server.",
            )

        page_count = 0
        page_texts: list[str] = []
        has_images = False
        try:
            doc = fitz.open(stream=file_bytes, filetype="pdf")
            page_count = len(doc)
            for page in doc:
                page_texts.append(page.get_text() or "")
                if not has_images:
                    try:
                        has_images = bool(page.get_images(full=False))
                    except Exception:
                        pass
            doc.close()
        except Exception as e:
            return self._unextracted_protocol(
                filename,
                status="extraction_failed",
                page_count=0,
                reason=f"PDF could not be read: {e}",
            )

        if page_count == 0:
            return self._unextracted_protocol(
                filename,
                status="extraction_failed",
                page_count=0,
                reason="Uploaded PDF contains zero pages.",
            )

        full_text = "\n".join(page_texts)
        stripped_len = len(full_text.strip())
        if stripped_len == 0 or (stripped_len < 80 and has_images):
            return self._unextracted_protocol(
                filename,
                status="ocr_required",
                page_count=page_count,
                reason=(
                    "Scanned or image-only PDF detected (no searchable digital text extracted, and OCR is not enabled on this server). "
                    "Please upload an OCR-processed PDF or verify clinical criteria manually before screening."
                ),
            )

        page_lines: list[tuple[int, str]] = []
        for page_idx, p_text in enumerate(page_texts, start=1):
            for raw_line in p_text.splitlines():
                page_lines.append((page_idx, raw_line))

        table_visits = self._extract_visits_from_pdf_tables(file_bytes)
        return self._parse_text(
            full_text,
            filename,
            page_count,
            file_bytes=file_bytes,
            table_visits=table_visits,
            page_lines=page_lines,
        )

    def _extract_visits_from_pdf_tables(self, file_bytes: bytes) -> list[ProtocolVisit]:
        """Attempts structured SoA table extraction via pdfplumber for tabular matrices."""
        if not PDFPLUMBER_AVAILABLE:
            return []

        visits_by_col: list[tuple[str, int, list[AssessmentProcedure]]] = []
        try:
            with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
                for page in pdf.pages[:60]:
                    tables = page.extract_tables() or []
                    for table in tables:
                        if not table or len(table) < 2:
                            continue
                        header_row = [str(c or "").strip() for c in table[0]]
                        visit_cols: list[tuple[int, str, int]] = []
                        running_week = -5
                        for col_idx, col_title in enumerate(header_row[1:], start=1):
                            if not col_title:
                                continue
                            norm_col = _normalize(col_title)
                            if any(re.search(pat, norm_col) for pat in VISIT_HEADER_PATTERNS):
                                wk = _infer_week_number(col_title, running_week)
                                running_week = wk
                                visit_cols.append((col_idx, col_title[:65], wk))
                        if len(visit_cols) < 3:
                            continue

                        col_procs: dict[int, list[AssessmentProcedure]] = {c[0]: [] for c in visit_cols}
                        for row in table[1:]:
                            if not row:
                                continue
                            proc_label = str(row[0] or "").strip()
                            if not proc_label or len(proc_label) < 2:
                                continue
                            matched_keys = _detect_procedures_in_line(proc_label)
                            for col_idx, _title, _wk in visit_cols:
                                if col_idx < len(row) and _cell_is_marked(row[col_idx]):
                                    if matched_keys:
                                        for k in matched_keys:
                                            if k in STANDARD_PROCEDURE_CATALOG:
                                                proc = AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG[k])
                                                if not any(existing.name == proc.name for existing in col_procs[col_idx]):
                                                    col_procs[col_idx].append(proc)
                                    elif len(proc_label) <= 80:
                                        clean_label = re.sub(r"\s+", " ", proc_label)
                                        if not any(existing.name == clean_label for existing in col_procs[col_idx]):
                                            col_procs[col_idx].append(
                                                AssessmentProcedure(
                                                    name=clean_label,
                                                    category=InvasivenessTier.MINIMALLY_INVASIVE,
                                                    invasiveness_weight=2.0,
                                                    estimated_duration_minutes=20,
                                                    fasting_required=False,
                                                )
                                            )

                        for col_idx, title, wk in visit_cols:
                            procs = col_procs[col_idx]
                            visits_by_col.append((title, wk, procs))
                        if len(visits_by_col) >= 3:
                            break
                    if len(visits_by_col) >= 3:
                        break
        except Exception:
            return []

        return [
            ProtocolVisit(
                visit_id=f"V-{idx:02d}",
                week_number=wk,
                visit_name=title,
                procedures=procs,
            )
            for idx, (title, wk, procs) in enumerate(visits_by_col[:20], start=1)
        ]

    def _find_evidence_location(
        self,
        page_lines: list[tuple[int, str]],
        pattern: str,
        default_page: int = 1,
        fallback_pattern: Optional[str] = None,
    ) -> tuple[Optional[int], Optional[str]]:
        """Locates first matching snippet and 1-based page number from parsed page lines."""
        for page_num, line in page_lines:
            normalized = re.sub(r"\s+", " ", line).strip()
            if re.search(pattern, normalized, re.IGNORECASE):
                return page_num, normalized[:240]
        if fallback_pattern:
            for page_num, line in page_lines:
                normalized = re.sub(r"\s+", " ", line).strip()
                if re.search(fallback_pattern, normalized, re.IGNORECASE):
                    return page_num, normalized[:240]
        return (default_page if page_lines else None), None

    def _extract_lab_cutoff(
        self,
        text: str,
        page_lines: list[tuple[int, str]],
        patterns: list[tuple[str, float, float, float]],
    ) -> tuple[Optional[float], Optional[int], Optional[str], Optional[str]]:
        """
        Extracts a bounded numeric lab threshold from patterns = [(regex, scale, lo, hi)].
        Returns (value, source_page, source_text, conflict_details).
        """
        found: list[tuple[float, Optional[int], str]] = []
        for pat, scale, lo, hi in patterns:
            for m in re.finditer(pat, text, re.IGNORECASE):
                raw_num = float(m.group(1).replace(",", ""))
                val = raw_num * scale
                if scale > 1.0 and raw_num > 50.0:
                    # Value already expressed per uL (e.g., 1500/uL vs 1.5 x 10^9/L)
                    val = raw_num
                if lo <= val <= hi:
                    pg, line_snip = self._find_evidence_location(page_lines, re.escape(m.group(0)))
                    snip = line_snip or text[max(0, m.start() - 15):min(len(text), m.end() + 25)].strip()
                    if not any(abs(existing[0] - val) < 1e-6 for existing in found):
                        found.append((val, pg, snip))
        if not found:
            return None, None, None, None
        if len(found) > 1:
            vals_desc = ", ".join(str(x[0]) for x in found)
            return None, found[0][1], found[0][2], f"Conflicting lab thresholds detected: {vals_desc}"
        return found[0][0], found[0][1], found[0][2], None

    def _parse_text(
        self,
        full_text: str,
        filename: str,
        page_count: int,
        file_bytes: Optional[bytes] = None,
        table_visits: Optional[list[ProtocolVisit]] = None,
        page_lines: Optional[list[tuple[int, str]]] = None,
    ) -> ClinicalTrialProtocol:
        lines = full_text.splitlines()
        tracked_lines = page_lines if page_lines is not None else [(1, ln) for ln in lines]

        # ── 1. Title & metadata extraction (never fabricate unrecognized clinical claims) ─
        title = self._extract_title(lines, filename)
        phase = self._extract_phase(full_text)
        indication = self._extract_indication(full_text)
        target_enrollment = self._extract_enrollment(full_text)

        # ── 2. Section segmentation ───────────────────────────────────────────
        sections = self._segment_sections(lines)
        inclusion = self._extract_criteria_bullets(sections.get("inclusion", []), "inclusion")
        exclusion = self._extract_criteria_bullets(sections.get("exclusion", []), "exclusion")

        elig_lines = sections.get("inclusion", []) + sections.get("exclusion", [])
        eligibility_text = "\n".join(elig_lines) if elig_lines else full_text[:18000]
        elig_page_lines = [
            (pg, ln) for pg, ln in tracked_lines if ln.strip() in set(elig_lines)
        ] or tracked_lines

        inclusion_blob = " ".join(inclusion).lower() if inclusion else ""
        exclusion_blob = " ".join(exclusion).lower() if exclusion else ""
        elig_blob = f"{inclusion_blob} {exclusion_blob}".strip().lower() or eligibility_text.lower()

        structured_filters: dict[str, Any] = {}
        structured_criteria: list[StructuredCriterion] = []
        extraction_warnings: list[str] = []
        missing_domains: list[str] = []

        # ── 3A. Age Eligibility (explicit only; never defaults to 18) ────────
        min_age_hits, max_age_hits = _extract_age_candidates(eligibility_text)
        distinct_min_ages = sorted({v for v, _ in min_age_hits})
        distinct_max_ages = sorted({v for v, _ in max_age_hits})
        age_conflict = None
        if len(distinct_min_ages) > 1 or len(distinct_max_ages) > 1:
            age_conflict = (
                f"Conflicting age bounds detected (min: {distinct_min_ages or 'none'}, max: {distinct_max_ages or 'none'})."
            )
        elif distinct_min_ages and distinct_max_ages and distinct_min_ages[0] > distinct_max_ages[0]:
            age_conflict = f"Invalid conflicting age range: min_age {distinct_min_ages[0]} > max_age {distinct_max_ages[0]}."

        min_age = distinct_min_ages[0] if len(distinct_min_ages) == 1 and not age_conflict else None
        max_age = distinct_max_ages[0] if len(distinct_max_ages) == 1 and not age_conflict else None

        if age_conflict:
            pg, snip = self._find_evidence_location(elig_page_lines, r"\b(?:age|aged|years?)\b")
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id="CRIT-AGE",
                    description="Ambiguous or conflicting age requirement extracted from protocol",
                    criterion_type="CONFLICT",
                    clinical_parameter="age",
                    comparator="UNSPECIFIED",
                    threshold=None,
                    unit="years",
                    source_section="Inclusion/Exclusion Criteria",
                    source_type="PDF_EXTRACTED",
                    source_page=pg,
                    source_text=snip,
                    extraction_method="deterministic_regex",
                    extraction_confidence=None,
                    validation_status="AMBIGUOUS",
                    review_status="AMBIGUOUS",
                    conflict_details=age_conflict,
                )
            )
            extraction_warnings.append(age_conflict)
        elif min_age is not None or max_age is not None:
            if min_age is not None:
                structured_filters["min_age"] = min_age
            if max_age is not None:
                structured_filters["max_age"] = max_age
            snip_src = (min_age_hits[0][1] if min_age_hits else max_age_hits[0][1])
            snip_first_line = snip_src.splitlines()[0].strip()[:30] if snip_src else ""
            pg, line_snip = self._find_evidence_location(
                elig_page_lines,
                re.escape(snip_first_line) if snip_first_line else r"\bage\b",
                fallback_pattern=r"\b(?:age|years\s+of\s+age|adults)\b",
            )
            desc_parts = []
            if min_age is not None:
                desc_parts.append(f">= {min_age}")
            if max_age is not None:
                desc_parts.append(f"<= {max_age}")
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id="CRIT-AGE",
                    description=f"Age {' and '.join(desc_parts)} years",
                    criterion_type="INCLUSION",
                    clinical_parameter="age",
                    comparator=">=" if min_age is not None else "<=",
                    threshold=min_age if min_age is not None else max_age,
                    unit="years",
                    source_section="Inclusion Criteria",
                    source_type="PDF_EXTRACTED",
                    source_page=pg,
                    source_text=line_snip or snip_src,
                    extraction_method="deterministic_regex",
                    extraction_confidence=0.95,
                    confidence_calibrated=False,
                    validation_status="VALIDATED",
                    review_status="VERIFIED",
                )
            )
        else:
            missing_domains.append("age")
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id="CRIT-AGE",
                    description="Age eligibility threshold not specified in uploaded protocol",
                    criterion_type="MISSING",
                    clinical_parameter="age",
                    comparator="UNSPECIFIED",
                    threshold=None,
                    unit="years",
                    source_section=None,
                    source_type="UNKNOWN",
                    source_page=None,
                    source_text=None,
                    extraction_method="unknown",
                    extraction_confidence=None,
                    validation_status="UNEXTRACTED",
                    review_status="UNEXTRACTED",
                )
            )

        # ── 3B. ECOG Performance Status (never defaults to 1) ────────────────
        ecog_hits = _extract_ecog_candidates(eligibility_text, excl_text="\n".join(exclusion))
        distinct_ecog = sorted({val for val, _, _ in ecog_hits})
        if len(distinct_ecog) > 1:
            ecog_conflict = f"Conflicting ECOG performance bounds detected: {', '.join(str(x) for x in distinct_ecog)}."
            pg, _ = self._find_evidence_location(elig_page_lines, r"\becog|performance\s+status|karnofsky\b")
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id="CRIT-ECOG",
                    description="Ambiguous ECOG threshold requires investigator review",
                    criterion_type="CONFLICT",
                    clinical_parameter="ecog_score",
                    comparator="UNSPECIFIED",
                    threshold=None,
                    source_section="Inclusion/Exclusion Criteria",
                    source_type="PDF_EXTRACTED",
                    source_page=pg,
                    source_text=ecog_hits[0][2],
                    extraction_method="deterministic_regex",
                    extraction_confidence=None,
                    validation_status="AMBIGUOUS",
                    review_status="AMBIGUOUS",
                    conflict_details=ecog_conflict,
                )
            )
            extraction_warnings.append(ecog_conflict)
        elif len(distinct_ecog) == 1:
            max_ecog_val = distinct_ecog[0]
            ecog_method = ecog_hits[0][1]
            snip = ecog_hits[0][2]
            snip_first_line = snip.splitlines()[0].strip()[:30] if snip else ""
            pg, line_snip = self._find_evidence_location(
                elig_page_lines,
                re.escape(snip_first_line) if snip_first_line else r"\becog\b",
                fallback_pattern=r"\b(?:ecog|performance\s+status|karnofsky)\b",
            )
            is_proxy = ecog_method == "karnofsky_proxy"
            structured_filters["max_ecog"] = max_ecog_val
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id="CRIT-ECOG",
                    description=(
                        f"ECOG Performance Status <= {max_ecog_val}"
                        + (" (proxy derived from Karnofsky score — review required)" if is_proxy else "")
                    ),
                    criterion_type="INCLUSION",
                    clinical_parameter="ecog_score",
                    comparator="<=",
                    threshold=max_ecog_val,
                    source_section="Inclusion Criteria",
                    source_type="PDF_EXTRACTED",
                    source_page=pg,
                    source_text=line_snip or snip,
                    extraction_method="deterministic_regex",
                    extraction_confidence=None if is_proxy else 0.95,
                    confidence_calibrated=False,
                    validation_status="UNVALIDATED" if is_proxy else "VALIDATED",
                    review_status="NEEDS_REVIEW" if is_proxy else "VERIFIED",
                )
            )
        else:
            missing_domains.append("ecog_score")
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id="CRIT-ECOG",
                    description="ECOG performance status threshold not specified in uploaded protocol",
                    criterion_type="MISSING",
                    clinical_parameter="ecog_score",
                    comparator="UNSPECIFIED",
                    threshold=None,
                    source_type="UNKNOWN",
                    extraction_method="unknown",
                    extraction_confidence=None,
                    validation_status="UNEXTRACTED",
                    review_status="UNEXTRACTED",
                )
            )

        # ── 3C. Renal Function / eGFR (never defaults to 60.0) ───────────────
        egfr_hits = _extract_egfr_candidates(eligibility_text)
        distinct_egfr = sorted({val for val, _, _ in egfr_hits})
        if len(distinct_egfr) > 1:
            egfr_conflict = (
                f"Conflicting renal eGFR/CrCl cutoffs detected: {', '.join(str(v) for v in distinct_egfr)} mL/min."
            )
            pg, _ = self._find_evidence_location(elig_page_lines, r"\b(?:e?gfr|creatinine\s+clearance|clcr|crcl)\b")
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id="CRIT-EGFR",
                    description="Conflicting renal clearance (eGFR) thresholds detected",
                    criterion_type="CONFLICT",
                    clinical_parameter="egfr_ml_min",
                    comparator="UNSPECIFIED",
                    threshold=None,
                    unit="mL/min/1.73m2",
                    source_section="Inclusion/Exclusion Criteria",
                    source_type="PDF_EXTRACTED",
                    source_page=pg,
                    source_text=egfr_hits[0][2],
                    extraction_method="deterministic_regex",
                    extraction_confidence=None,
                    validation_status="AMBIGUOUS",
                    review_status="AMBIGUOUS",
                    conflict_details=egfr_conflict,
                )
            )
            extraction_warnings.append(egfr_conflict)
        elif len(distinct_egfr) == 1:
            min_egfr_val = min(200.0, max(10.0, distinct_egfr[0]))
            comp_kind = egfr_hits[0][1]
            snip = egfr_hits[0][2]
            snip_first_line = snip.splitlines()[0].strip()[:30] if snip else ""
            pg, line_snip = self._find_evidence_location(
                elig_page_lines,
                re.escape(snip_first_line) if snip_first_line else r"\b(?:e?gfr|crcl)\b",
                fallback_pattern=r"\b(?:e?gfr|creatinine\s+clearance|clcr|crcl)\b",
            )
            is_excl_derived = comp_kind == "excl_<"
            structured_filters["min_egfr"] = min_egfr_val
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id="CRIT-EGFR",
                    description=f"Renal clearance eGFR >= {int(min_egfr_val)} mL/min",
                    criterion_type="INCLUSION",
                    clinical_parameter="egfr_ml_min",
                    comparator=">=",
                    threshold=min_egfr_val,
                    unit="mL/min/1.73m2",
                    source_section="Exclusion Criteria" if is_excl_derived else "Inclusion Criteria",
                    source_type="PDF_EXTRACTED",
                    source_page=pg,
                    source_text=line_snip or snip,
                    extraction_method="deterministic_regex",
                    extraction_confidence=None if is_excl_derived else 0.95,
                    confidence_calibrated=False,
                    validation_status="UNVALIDATED" if is_excl_derived else "VALIDATED",
                    review_status="NEEDS_REVIEW" if is_excl_derived else "VERIFIED",
                )
            )
        else:
            missing_domains.append("egfr_ml_min")
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id="CRIT-EGFR",
                    description="Renal clearance (eGFR) threshold not specified in uploaded protocol",
                    criterion_type="MISSING",
                    clinical_parameter="egfr_ml_min",
                    comparator="UNSPECIFIED",
                    threshold=None,
                    unit="mL/min/1.73m2",
                    source_type="UNKNOWN",
                    extraction_method="unknown",
                    extraction_confidence=None,
                    validation_status="UNEXTRACTED",
                    review_status="UNEXTRACTED",
                )
            )

        # ── 3D. CNS Metastases (never invents CNS exclusion when unmentioned) ─
        cns_clauses = [
            ln for ln in (inclusion + exclusion if (inclusion or exclusion) else eligibility_text.splitlines())
            if re.search(r"\b(?:cns|brain\s+metastas(?:is|es)?|brain\s+mets?|central\s+nervous|leptomeningeal)\b", ln, re.IGNORECASE)
        ]
        if cns_clauses:
            cns_blob = " ".join(cns_clauses).lower()
            blanket_cns = any(
                tok in cns_blob
                for tok in ("regardless of", "any known brain", "known or suspected", "history of brain metastases")
            )
            stable_allowed = any(
                tok in cns_blob
                for tok in ("stable treated", "treated and stable", "radiographically stable", "treated brain metastases permitted", "stable lesions permitted", "treated permitted")
            )
            active_excluded = any(
                tok in cns_blob
                for tok in ("untreated", "active", "symptomatic", "uncontrolled", "excluded", "leptomeningeal")
            )
            pg, line_snip = self._find_evidence_location(elig_page_lines, r"\b(?:cns|brain|central\s+nervous|leptomeningeal)\b")

            if blanket_cns and stable_allowed:
                cns_conflict = "Conflicting CNS rules: one clause excludes any known brain metastases while another permits stable treated lesions."
                structured_criteria.append(
                    StructuredCriterion(
                        criterion_id="CRIT-CNS",
                        description="Conflicting CNS metastasis rules require human review",
                        criterion_type="CONFLICT",
                        clinical_parameter="has_active_brain_mets",
                        comparator="UNSPECIFIED",
                        threshold=None,
                        is_hard_rule=True,
                        source_section="Inclusion/Exclusion Criteria",
                        source_type="PDF_EXTRACTED",
                        source_page=pg,
                        source_text=line_snip or cns_clauses[0][:240],
                        extraction_method="deterministic_regex",
                        extraction_confidence=None,
                        validation_status="AMBIGUOUS",
                        review_status="AMBIGUOUS",
                        conflict_details=cns_conflict,
                    )
                )
                extraction_warnings.append(cns_conflict)
            else:
                allow_stable = bool(stable_allowed) or (active_excluded and not blanket_cns)
                structured_filters["exclude_active_brain_mets"] = True
                structured_filters["allow_stable_brain_mets"] = allow_stable
                structured_criteria.append(
                    StructuredCriterion(
                        criterion_id="CRIT-CNS",
                        description=(
                            "No active or stable CNS metastases permitted"
                            if not allow_stable
                            else "Untreated/active CNS metastases excluded (stable treated permitted)"
                        ),
                        criterion_type="EXCLUSION",
                        clinical_parameter="has_active_brain_mets",
                        comparator="!=",
                        threshold=True,
                        is_hard_rule=True,
                        source_section="Exclusion Criteria",
                        source_type="PDF_EXTRACTED",
                        source_page=pg,
                        source_text=line_snip or cns_clauses[0][:240],
                        extraction_method="deterministic_regex",
                        extraction_confidence=0.95,
                        confidence_calibrated=False,
                        validation_status="VALIDATED",
                        review_status="VERIFIED",
                    )
                )
        else:
            missing_domains.append("cns_status")
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id="CRIT-CNS",
                    description="CNS metastasis eligibility criteria not specified in uploaded protocol",
                    criterion_type="MISSING",
                    clinical_parameter="has_active_brain_mets",
                    comparator="UNSPECIFIED",
                    threshold=None,
                    is_hard_rule=True,
                    source_type="UNKNOWN",
                    extraction_method="unknown",
                    extraction_confidence=None,
                    validation_status="UNEXTRACTED",
                    review_status="UNEXTRACTED",
                )
            )

        # ── 3E. Cancer Stage & Indication (explicit tokens only; no default NSCLC stage list) ─
        explicit_stages: list[str] = []
        stage_map = [
            (r"\bstage\s+i\s*\(iss\)", "Stage I (ISS)"),
            (r"\bstage\s+ii\s*\(iss\)", "Stage II (ISS)"),
            (r"\bstage\s+iii\s*\(iss\)", "Stage III (ISS)"),
            (r"\bstage\s+iiia\b", "Stage IIIA"),
            (r"\bstage\s+iiib\b", "Stage IIIB"),
            (r"\bstage\s+iiic\b", "Stage IIIC"),
            (r"\bstage\s+iv\s*\(oligometastatic\)", "Stage IV (Oligometastatic)"),
            (r"\bstage\s+iv\s*\(polymetastatic\)", "Stage IV (Polymetastatic)"),
            (r"\bstage\s+iv\b", "Stage IV"),
            (r"\bstage\s+ii\b", "Stage II"),
            (r"\bstage\s+i\b", "Stage I"),
        ]
        stage_search_text = f"{title} {eligibility_text}"
        for pat, label in stage_map:
            if re.search(pat, stage_search_text, re.IGNORECASE):
                if label == "Stage IV":
                    for sub in ("Stage IV (Oligometastatic)", "Stage IV (Polymetastatic)"):
                        if sub not in explicit_stages:
                            explicit_stages.append(sub)
                elif label not in explicit_stages:
                    explicit_stages.append(label)

        inferred_metastatic_stage = False
        if not explicit_stages and re.search(r"\bmetastatic\b", stage_search_text, re.IGNORECASE):
            explicit_stages = ["Stage IV (Oligometastatic)", "Stage IV (Polymetastatic)"]
            inferred_metastatic_stage = True

        if explicit_stages:
            structured_filters["allowed_stages"] = explicit_stages
            pg, line_snip = self._find_evidence_location(
                tracked_lines, r"\b(?:stage\s+[iv]+[abc]*|metastatic)\b"
            )
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id="CRIT-STAGE",
                    description=f"Eligible cancer stages: {', '.join(explicit_stages)}",
                    criterion_type="INCLUSION",
                    clinical_parameter="cancer_stage",
                    comparator="IN",
                    threshold=explicit_stages,
                    source_section="Eligibility / Title",
                    source_type="PDF_EXTRACTED",
                    source_page=pg,
                    source_text=line_snip,
                    extraction_method="deterministic_regex",
                    extraction_confidence=None if inferred_metastatic_stage else 0.95,
                    confidence_calibrated=False,
                    validation_status="UNVALIDATED" if inferred_metastatic_stage else "VALIDATED",
                    review_status="NEEDS_REVIEW" if inferred_metastatic_stage else "VERIFIED",
                )
            )
        else:
            missing_domains.append("cancer_stage")
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id="CRIT-STAGE",
                    description="Cancer stage eligibility not specified in uploaded protocol",
                    criterion_type="MISSING",
                    clinical_parameter="cancer_stage",
                    comparator="UNSPECIFIED",
                    threshold=None,
                    source_type="UNKNOWN",
                    extraction_method="unknown",
                    extraction_confidence=None,
                    validation_status="UNEXTRACTED",
                    review_status="UNEXTRACTED",
                )
            )

        # ── 3F. Autoimmune Exclusion (explicit only) ─────────────────────────
        autoimmune_clauses = [
            ln for ln in (inclusion + exclusion if (inclusion or exclusion) else eligibility_text.splitlines())
            if re.search(r"\bautoimmune\b", ln, re.IGNORECASE)
        ]
        if autoimmune_clauses:
            auto_blob = " ".join(autoimmune_clauses).lower()
            pg, line_snip = self._find_evidence_location(elig_page_lines, r"\bautoimmune\b")
            permits_auto = "permitted" in auto_blob or "allowed" in auto_blob or "not excluded" in auto_blob
            excludes_auto = any(tok in auto_blob for tok in ("active autoimmune", "history of", "immunosuppressive", "excluded")) or any(
                "autoimmune" in ex.lower() for ex in exclusion
            )
            if permits_auto and excludes_auto:
                auto_conflict = "Conflicting autoimmune disease rules found in eligibility text."
                structured_criteria.append(
                    StructuredCriterion(
                        criterion_id="CRIT-AUTOIMMUNE",
                        description="Conflicting autoimmune eligibility requirement",
                        criterion_type="CONFLICT",
                        clinical_parameter="has_active_autoimmune",
                        comparator="UNSPECIFIED",
                        threshold=None,
                        is_hard_rule=True,
                        source_section="Inclusion/Exclusion Criteria",
                        source_type="PDF_EXTRACTED",
                        source_page=pg,
                        source_text=line_snip or autoimmune_clauses[0][:240],
                        extraction_method="deterministic_regex",
                        extraction_confidence=None,
                        validation_status="AMBIGUOUS",
                        review_status="AMBIGUOUS",
                        conflict_details=auto_conflict,
                    )
                )
                extraction_warnings.append(auto_conflict)
            else:
                excl_flag = not permits_auto
                structured_filters["exclude_active_autoimmune"] = excl_flag
                structured_criteria.append(
                    StructuredCriterion(
                        criterion_id="CRIT-AUTOIMMUNE",
                        description="Active autoimmune disease excluded" if excl_flag else "Autoimmune disease permitted per protocol",
                        criterion_type="EXCLUSION",
                        clinical_parameter="has_active_autoimmune",
                        comparator="!=" if excl_flag else "==",
                        threshold=True if excl_flag else None,
                        is_hard_rule=excl_flag,
                        source_section="Exclusion Criteria" if excl_flag else "Inclusion Criteria",
                        source_type="PDF_EXTRACTED",
                        source_page=pg,
                        source_text=line_snip or autoimmune_clauses[0][:240],
                        extraction_method="deterministic_regex",
                        extraction_confidence=0.95,
                        confidence_calibrated=False,
                        validation_status="VALIDATED",
                        review_status="VERIFIED",
                    )
                )
        else:
            missing_domains.append("autoimmune_status")

        # ── 3G. Prior Systemic Therapy Lines (explicit only) ─────────────────
        prior_min_hits = [int(m.group(1)) for m in re.finditer(r"(?:>=|≥|at\s+least)\s*(\d{1,2})\s*prior\s+(?:lines?|regimens?)", eligibility_text, re.IGNORECASE)]
        prior_max_hits = [int(m.group(1)) for m in re.finditer(r"(?:<=|≤|no\s+more\s+than|at\s+most|up\s+to)\s*(\d{1,2})\s*prior\s+(?:lines?|regimens?)", eligibility_text, re.IGNORECASE)]
        mentions_naive = bool(
            re.search(r"\b(?:treatment[-\s]na[iï]ve|previously\s+untreated|first[-\s]line|no\s+prior\s+systemic\s+therapy)\b", f"{title} {eligibility_text}", re.IGNORECASE)
        )
        excludes_prior_tx = any(
            re.search(r"\bprior\s+systemic\s+(?:therapy|chemotherapy|treatment)\b", ex, re.IGNORECASE)
            and not re.search(r"(?:permitted|allowed|unless|>=|at\s+least)", ex, re.IGNORECASE)
            for ex in exclusion
        )

        if (mentions_naive or excludes_prior_tx) and prior_min_hits and any(v > 0 for v in prior_min_hits):
            prior_conflict = f"Conflicting prior-treatment rules: both treatment-naive and >= {prior_min_hits[0]} prior lines stated."
            pg, line_snip = self._find_evidence_location(elig_page_lines, r"prior\s+(?:lines?|systemic|untreated|na[iï]ve)")
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id="CRIT-PRIOR",
                    description="Conflicting prior systemic therapy requirements",
                    criterion_type="CONFLICT",
                    clinical_parameter="prior_lines",
                    comparator="UNSPECIFIED",
                    threshold=None,
                    source_section="Eligibility Criteria",
                    source_type="PDF_EXTRACTED",
                    source_page=pg,
                    source_text=line_snip,
                    extraction_method="deterministic_regex",
                    extraction_confidence=None,
                    validation_status="AMBIGUOUS",
                    review_status="AMBIGUOUS",
                    conflict_details=prior_conflict,
                )
            )
            extraction_warnings.append(prior_conflict)
        elif prior_min_hits or prior_max_hits or mentions_naive or excludes_prior_tx:
            if prior_min_hits:
                structured_filters["min_prior_lines"] = min(10, max(0, prior_min_hits[0]))
            if prior_max_hits:
                structured_filters["max_prior_lines"] = min(10, max(0, prior_max_hits[0]))
            elif mentions_naive or excludes_prior_tx:
                structured_filters["max_prior_lines"] = 0
                if "min_prior_lines" not in structured_filters:
                    structured_filters["min_prior_lines"] = 0
            pg, line_snip = self._find_evidence_location(
                tracked_lines, r"(?:prior\s+(?:lines?|regimens?|systemic)|untreated|treatment[-\s]na[iï]ve)"
            )
            derived_phrase = not (prior_min_hits or prior_max_hits)
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id="CRIT-PRIOR",
                    description=(
                        f"Prior therapy lines: {structured_filters.get('min_prior_lines', 0)} - {structured_filters['max_prior_lines']}"
                        if "max_prior_lines" in structured_filters
                        else f"Prior therapy lines >= {structured_filters['min_prior_lines']}"
                    ),
                    criterion_type="INCLUSION",
                    clinical_parameter="prior_lines",
                    comparator=">=" if "min_prior_lines" in structured_filters and "max_prior_lines" not in structured_filters else "<=",
                    threshold=structured_filters.get("max_prior_lines", structured_filters.get("min_prior_lines")),
                    source_section="Eligibility Criteria",
                    source_type="PDF_EXTRACTED",
                    source_page=pg,
                    source_text=line_snip,
                    extraction_method="deterministic_regex",
                    extraction_confidence=None if derived_phrase else 0.95,
                    confidence_calibrated=False,
                    validation_status="UNVALIDATED" if derived_phrase else "VALIDATED",
                    review_status="NEEDS_REVIEW" if derived_phrase else "VERIFIED",
                )
            )
        else:
            missing_domains.append("prior_lines")

        # ── 3H. Hematologic & Hepatic Labs (explicit only; preserve provenance & conflicts) ─
        def _record_lab_criterion(
            crit_id: str,
            filter_key: str,
            param_name: str,
            label: str,
            val: Optional[float],
            pg: Optional[int],
            snip: Optional[str],
            conflict: Optional[str],
            comparator: str,
            unit: str,
        ) -> None:
            if conflict:
                structured_criteria.append(
                    StructuredCriterion(
                        criterion_id=crit_id,
                        description=f"Conflicting {label} thresholds detected",
                        criterion_type="CONFLICT",
                        clinical_parameter=param_name,
                        comparator="UNSPECIFIED",
                        threshold=None,
                        unit=unit,
                        source_section="Inclusion/Exclusion Criteria",
                        source_type="PDF_EXTRACTED",
                        source_page=pg,
                        source_text=snip,
                        extraction_method="deterministic_regex",
                        extraction_confidence=None,
                        validation_status="AMBIGUOUS",
                        review_status="AMBIGUOUS",
                        conflict_details=conflict,
                    )
                )
                extraction_warnings.append(conflict)
            elif val is not None:
                structured_filters[filter_key] = val
                structured_criteria.append(
                    StructuredCriterion(
                        criterion_id=crit_id,
                        description=f"{label} {comparator} {val:g} {unit}".strip(),
                        criterion_type="INCLUSION",
                        clinical_parameter=param_name,
                        comparator=comparator,
                        threshold=val,
                        unit=unit,
                        source_section="Inclusion Criteria",
                        source_type="PDF_EXTRACTED",
                        source_page=pg,
                        source_text=snip,
                        extraction_method="deterministic_regex",
                        extraction_confidence=0.95,
                        confidence_calibrated=False,
                        validation_status="VALIDATED",
                        review_status="VERIFIED",
                    )
                )

        anc_val, anc_pg, anc_snip, anc_conflict = self._extract_lab_cutoff(
            eligibility_text, elig_page_lines,
            [(r"\banc\s*(?:[≥>]=?|at\s+least)\s*(\d[\d,]*(?:\.\d+)?)", 1000.0, 100.0, 100000.0),
             (r"neutrophil[^;\n]*?(?:[≥>]=?|at\s+least)\s*(\d[\d,]*(?:\.\d+)?)", 1000.0, 100.0, 100000.0)],
        )
        _record_lab_criterion(
            "CRIT-ANC", "min_anc", "anc_cells_ul", "Absolute Neutrophil Count (ANC)",
            anc_val, anc_pg, anc_snip, anc_conflict, ">=", "/uL",
        )

        plt_val, plt_pg, plt_snip, plt_conflict = self._extract_lab_cutoff(
            eligibility_text, elig_page_lines,
            [(r"platelets?\s*(?:[≥>]=?|at\s+least)\s*(\d[\d,]*(?:\.\d+)?)", 1.0, 10.0, 5000.0)],
        )
        if plt_val is None and not plt_conflict:
            # Handle 100,000/uL format -> 100 x10^3/uL
            m_plt = re.search(r"platelets?\s*(?:[≥>]=?|at\s+least)\s*(\d{2,3}),?000\b", eligibility_text, re.IGNORECASE)
            if m_plt:
                plt_val = float(m_plt.group(1))
                plt_pg, plt_snip = self._find_evidence_location(elig_page_lines, re.escape(m_plt.group(0)))
        _record_lab_criterion(
            "CRIT-PLT", "min_platelets", "platelets_k_ul", "Platelet Count",
            plt_val, plt_pg, plt_snip, plt_conflict, ">=", "x10^3/uL",
        )

        hb_val, hb_pg, hb_snip, hb_conflict = self._extract_lab_cutoff(
            eligibility_text, elig_page_lines,
            [(r"(?:hemoglobin|hgb|hb)\s*(?:[≥>]=?|at\s+least)\s*(\d+(?:\.\d+)?)\s*g/dl", 1.0, 5.0, 25.0)],
        )
        _record_lab_criterion(
            "CRIT-HGB", "min_hemoglobin", "hemoglobin_g_dl", "Hemoglobin",
            hb_val, hb_pg, hb_snip, hb_conflict, ">=", "g/dL",
        )

        # Total Bilirubin: strictly separate explicit mg/dL vs explicit x ULN vs unitless (never conflate!)
        bili_mg_val, bili_mg_pg, bili_mg_snip, bili_mg_conflict = self._extract_lab_cutoff(
            eligibility_text, elig_page_lines,
            [(r"(?:total\s+)?bilirubin\s*(?:[≤<]=?)\s*(\d+(?:\.\d+)?)\s*mg/dl\b", 1.0, 0.2, 20.0)],
        )
        bili_uln_val, bili_uln_pg, bili_uln_snip, bili_uln_conflict = self._extract_lab_cutoff(
            eligibility_text, elig_page_lines,
            [(r"(?:total\s+)?bilirubin\s*(?:[≤<]=?)\s*(\d+(?:\.\d+)?)\s*x\s*uln\b", 1.0, 0.2, 10.0)],
        )
        if bili_mg_conflict or bili_uln_conflict or (bili_mg_val is not None and bili_uln_val is not None):
            bili_conf_msg = (
                bili_mg_conflict
                or bili_uln_conflict
                or f"Conflicting bilirubin thresholds detected ({bili_mg_val} mg/dL vs {bili_uln_val} x ULN)."
            )
            _record_lab_criterion(
                "CRIT-BILI", "max_total_bilirubin", "total_bilirubin_mg_dl", "Total Bilirubin",
                None, bili_mg_pg or bili_uln_pg, bili_mg_snip or bili_uln_snip, bili_conf_msg, "<=", "mg/dL",
            )
        elif bili_mg_val is not None:
            _record_lab_criterion(
                "CRIT-BILI", "max_total_bilirubin", "total_bilirubin_mg_dl", "Total Bilirubin",
                bili_mg_val, bili_mg_pg, bili_mg_snip, None, "<=", "mg/dL",
            )
        elif bili_uln_val is not None:
            _record_lab_criterion(
                "CRIT-BILI", "max_total_bilirubin_multiplier", "total_bilirubin_mg_dl", "Total Bilirubin",
                bili_uln_val, bili_uln_pg, bili_uln_snip, None, "<=", "x ULN",
            )
        else:
            bili_bare_m = re.search(
                r"(?:total\s+)?bilirubin\s*(?:[≤<]=?)\s*(\d+(?:\.\d+)?)(?!\s*(?:mg/dl|x\s*uln))\b",
                eligibility_text,
                re.IGNORECASE,
            )
            if bili_bare_m:
                bare_pg, bare_snip = self._find_evidence_location(elig_page_lines, re.escape(bili_bare_m.group(0)))
                unit_warn = (
                    f"Total bilirubin threshold ({bili_bare_m.group(1)}) lacks explicit unit ('mg/dL' vs 'x ULN'); "
                    "human review required before screening."
                )
                structured_criteria.append(
                    StructuredCriterion(
                        criterion_id="CRIT-BILI",
                        description=f"Total Bilirubin <= {bili_bare_m.group(1)} (unit unspecified — review required)",
                        criterion_type="INCLUSION",
                        clinical_parameter="total_bilirubin_mg_dl",
                        comparator="<=",
                        threshold=float(bili_bare_m.group(1)),
                        unit=None,
                        source_section="Inclusion Criteria",
                        source_type="PDF_EXTRACTED",
                        source_page=bare_pg,
                        source_text=bare_snip,
                        extraction_method="deterministic_regex",
                        extraction_confidence=None,
                        validation_status="AMBIGUOUS",
                        review_status="NEEDS_REVIEW",
                        conflict_details=unit_warn,
                    )
                )
                extraction_warnings.append(unit_warn)

        alt_mult_val, alt_pg, alt_snip, alt_conflict = self._extract_lab_cutoff(
            eligibility_text, elig_page_lines,
            [(r"\b(?:alt|ast/alt|ast\s+and\s+alt)\s*(?:[≤<]=?)\s*(\d+(?:\.\d+)?)\s*x\s*uln", 1.0, 0.5, 20.0)],
        )
        _record_lab_criterion(
            "CRIT-ALT", "max_alt_multiplier", "alt_u_l", "Alanine Aminotransferase (ALT)",
            alt_mult_val, alt_pg, alt_snip, alt_conflict, "<=", "x ULN",
        )

        # ── 3I. Indication, Disease Target & Biomarkers (never confuse eGFR kidney with EGFR mutation or invert polarity) ─
        is_tnbc = "tnbc" in indication.lower() or "triple-negative" in indication.lower()
        is_myeloma = "myeloma" in indication.lower()
        is_nsclc = "nsclc" in indication.lower() or "non-small cell" in indication.lower()

        def _record_biomarker_criterion(
            crit_id: str,
            param_name: str,
            description: str,
            ctype: str,
            comparator: str,
            threshold: Any,
            pattern: str,
            unit: Optional[str] = None,
            is_hard: bool = True,
            review_status: str = "VERIFIED",
            validation_status: str = "VALIDATED",
            conflict_details: Optional[str] = None,
            source_section: str = "Eligibility Criteria",
        ) -> None:
            pg, snip = self._find_evidence_location(elig_page_lines, pattern)
            structured_criteria.append(
                StructuredCriterion(
                    criterion_id=crit_id,
                    description=description,
                    criterion_type=ctype,
                    clinical_parameter=param_name,
                    comparator=comparator,
                    threshold=threshold,
                    unit=unit,
                    is_hard_rule=is_hard,
                    source_section=source_section,
                    source_type="PDF_EXTRACTED",
                    source_page=pg,
                    source_text=snip,
                    extraction_method="deterministic_regex",
                    extraction_confidence=0.95 if validation_status == "VALIDATED" else None,
                    confidence_calibrated=False,
                    validation_status=validation_status,
                    review_status=review_status,
                    conflict_details=conflict_details,
                )
            )

        if is_nsclc:
            structured_filters["target_cancer_types"] = ["NSCLC"]
            _record_biomarker_criterion(
                "CRIT-CANCER", "cancer_type", "Target cancer type: NSCLC", "INCLUSION", "IN",
                ["NSCLC"], r"\b(?:nsclc|non[-\s]small\s+cell\s+lung)\b", is_hard=True,
            )
            # Determine EGFR mutation polarity strictly from inclusion vs exclusion context
            egfr_mut_pat = (
                r"\begfr\s+(?:sensitizing\s+|activating\s+)?mutations?\b"
                r"|\bactivating\s+egfr\b"
                r"|\begfr\s+exon\s*19\b"
                r"|\begfr\s+l858r\b"
                r"|\begfr[-\s]*(?:positive|mutant)\b"
            )
            egfr_wt_pat = (
                r"\begfr\s+wild[-\s]?type\b"
                r"|\begfr[-\s]*negative\b"
                r"|\b(?:without|no|negative\s+for|absence\s+of|lack\s+of)\s+(?:documented\s+|known\s+|activating\s+|sensitizing\s+)?egfr\s+(?:sensitizing\s+|activating\s+)?(?:mutations?|exon\s*19|l858r)\b"
            )
            egfr_neg_required = False
            egfr_pos_required = False
            egfr_source_pat = egfr_mut_pat

            for ex in exclusion:
                if re.search(egfr_mut_pat, ex, re.IGNORECASE) and not re.search(
                    r"\begfr\s+wild[-\s]?type\b|\bunless\b|\bexcept\b", ex, re.IGNORECASE
                ):
                    egfr_neg_required = True
                    egfr_source_pat = egfr_mut_pat
            for inc in inclusion:
                if re.search(egfr_wt_pat, inc, re.IGNORECASE):
                    egfr_neg_required = True
                    egfr_source_pat = egfr_wt_pat
                elif re.search(egfr_mut_pat, inc, re.IGNORECASE):
                    egfr_pos_required = True
                    egfr_source_pat = egfr_mut_pat

            # Fallback when PDF had no segmented Inclusion/Exclusion headings
            if not inclusion and not exclusion:
                for ln in eligibility_text.splitlines():
                    if re.search(egfr_wt_pat, ln, re.IGNORECASE) or re.search(
                        r"\b(?:exclude|excluded|excluding)\b.*" + egfr_mut_pat, ln, re.IGNORECASE
                    ):
                        egfr_neg_required = True
                        egfr_source_pat = egfr_wt_pat
                    elif re.search(egfr_mut_pat, ln, re.IGNORECASE):
                        egfr_pos_required = True
                        egfr_source_pat = egfr_mut_pat

            if egfr_neg_required and egfr_pos_required:
                egfr_conflict = (
                    "Conflicting EGFR mutation rules detected (both mutation-positive inclusion and wild-type/exclusion signals)."
                )
                _record_biomarker_criterion(
                    "CRIT-EGFR-WT", "biomarker_egfr_positive",
                    "Conflicting EGFR mutation eligibility rules",
                    "CONFLICT", "UNSPECIFIED", None, egfr_source_pat,
                    review_status="AMBIGUOUS", validation_status="AMBIGUOUS",
                    conflict_details=egfr_conflict,
                )
                extraction_warnings.append(egfr_conflict)
            elif egfr_pos_required:
                pos_warn = (
                    "Protocol appears to require EGFR mutation-positive disease; automated cohort filtering "
                    "currently models EGFR wild-type exclusion only, so investigator review is required."
                )
                _record_biomarker_criterion(
                    "CRIT-EGFR-POS", "biomarker_egfr_positive",
                    "EGFR sensitizing mutation required (review required — not auto-filtered as negative)",
                    "INCLUSION", "==", True, egfr_source_pat,
                    review_status="NEEDS_REVIEW", validation_status="UNVALIDATED",
                    conflict_details=pos_warn, source_section="Inclusion Criteria",
                )
                extraction_warnings.append(pos_warn)
            elif egfr_neg_required:
                structured_filters["target_biomarker_egfr_negative"] = True
                _record_biomarker_criterion(
                    "CRIT-EGFR-WT", "biomarker_egfr_positive",
                    "EGFR mutation negative (wild-type) required",
                    "EXCLUSION", "!=", True, egfr_source_pat,
                    source_section="Exclusion Criteria",
                )
        elif is_tnbc:
            structured_filters["target_cancer_types"] = ["Breast Cancer", "TNBC", "Triple Negative", "Triple-Negative"]
            _record_biomarker_criterion(
                "CRIT-CANCER", "cancer_type", "Target cancer type: TNBC / Breast Cancer", "INCLUSION", "IN",
                structured_filters["target_cancer_types"], r"\b(?:tnbc|triple[-\s]?negative\s+breast)\b", is_hard=True,
            )
            if re.search(r"(?:\b(?:her2[-\s]*(?:negative|wild)|triple[-\s]?negative)\b|er[-,\s]*pr[-,\s]*her2[-])", elig_blob, re.IGNORECASE):
                structured_filters["target_biomarker_her2_negative"] = True
                structured_filters["target_biomarker_hormone_receptor_negative"] = True
                _record_biomarker_criterion(
                    "CRIT-HER2-NEG", "biomarker_her2_positive",
                    "HER2-negative status required", "EXCLUSION", "!=", True,
                    r"\b(?:her2[-\s]*(?:negative|wild)|triple[-\s]?negative|er[-,\s]*pr[-,\s]*her2[-])",
                )
                _record_biomarker_criterion(
                    "CRIT-HR-NEG", "biomarker_hr_positive",
                    "Hormone receptor-negative (ER-/PR-) status required", "EXCLUSION", "!=", True,
                    r"\b(?:er[-,\s]*pr[-]|triple[-\s]?negative|hormone\s+receptor[-\s]*negative)",
                )
        elif is_myeloma:
            structured_filters["target_cancer_types"] = ["Multiple Myeloma"]
            _record_biomarker_criterion(
                "CRIT-CANCER", "cancer_type", "Target cancer type: Multiple Myeloma", "INCLUSION", "IN",
                ["Multiple Myeloma"], r"\b(?:multiple\s+)?myeloma\b", is_hard=True,
            )
            if re.search(r"\bbcma\b", elig_blob, re.IGNORECASE):
                structured_filters["target_biomarker_bcma_positive"] = True
                _record_biomarker_criterion(
                    "CRIT-BCMA-POS", "biomarker_bcma_positive",
                    "BCMA-positive expression required", "INCLUSION", "==", True, r"\bbcma\b",
                )
        elif indication != "Unspecified":
            structured_filters["target_cancer_types"] = [indication]
            _record_biomarker_criterion(
                "CRIT-CANCER", "cancer_type", f"Target cancer type: {indication}", "INCLUSION", "IN",
                [indication], re.escape(indication.split("(")[0].strip()), is_hard=True,
            )
        else:
            missing_domains.append("indication_or_biomarker")

        # PD-L1: strictly separate TPS vs CPS vs unspecified assay (never conflate CPS with TPS!)
        pdl1_tps_pat = r"pd-?l1\s+(?:tumor\s+proportion\s+score\s*\(?tps\)?|tps)\s*(?:[≥>]=?|of\s+)\s*(\d{1,3}(?:\.\d+)?)\s*%?"
        pdl1_cps_pat = r"pd-?l1\s+(?:combined\s+positive\s+score\s*\(?cps\)?|cps)\s*(?:[≥>]=?|of\s+)\s*(\d{1,3}(?:\.\d+)?)\s*%?"
        pdl1_tps_m = re.search(pdl1_tps_pat, elig_blob, re.IGNORECASE)
        pdl1_cps_m = re.search(pdl1_cps_pat, elig_blob, re.IGNORECASE)
        if pdl1_tps_m:
            pdl1_val = float(pdl1_tps_m.group(1))
            if 0.0 <= pdl1_val <= 100.0:
                structured_filters["min_pdl1_tps"] = pdl1_val
                _record_biomarker_criterion(
                    "CRIT-PDL1", "pdl1_tps_pct", f"PD-L1 TPS >= {pdl1_val:g}%",
                    "INCLUSION", ">=", pdl1_val, pdl1_tps_pat, unit="%", is_hard=True,
                )
        if pdl1_cps_m:
            cps_val = float(pdl1_cps_m.group(1))
            if 0.0 <= cps_val <= 100.0:
                cps_warn = (
                    f"PD-L1 CPS >= {cps_val:g} detected; Combined Positive Score (CPS) is distinct from "
                    "Tumor Proportion Score (TPS) and is not mapped to min_pdl1_tps. Investigator review required."
                )
                _record_biomarker_criterion(
                    "CRIT-PDL1-CPS", "pdl1_cps_score",
                    f"PD-L1 CPS >= {cps_val:g} (distinct from TPS — review required)",
                    "INCLUSION", ">=", cps_val, pdl1_cps_pat, unit="CPS", is_hard=True,
                    review_status="NEEDS_REVIEW", validation_status="UNVALIDATED",
                    conflict_details=cps_warn,
                )
                extraction_warnings.append(cps_warn)
        if not pdl1_tps_m and not pdl1_cps_m:
            pdl1_unspec_pat = r"pd-?l1\s*(?:expression\s*)?(?:[≥>]=?|of\s+)\s*(\d{1,3}(?:\.\d+)?)\s*%?"
            pdl1_unspec_m = re.search(pdl1_unspec_pat, elig_blob, re.IGNORECASE)
            if pdl1_unspec_m:
                u_val = float(pdl1_unspec_m.group(1))
                if 0.0 <= u_val <= 100.0:
                    unspec_warn = (
                        f"PD-L1 >= {u_val:g} detected without specifying TPS vs CPS assay; "
                        "not assumed to be TPS. Investigator review required."
                    )
                    _record_biomarker_criterion(
                        "CRIT-PDL1", "pdl1_tps_pct",
                        f"PD-L1 >= {u_val:g} (assay TPS vs CPS unspecified — review required)",
                        "INCLUSION", ">=", u_val, pdl1_unspec_pat, unit=None, is_hard=True,
                        review_status="NEEDS_REVIEW", validation_status="AMBIGUOUS",
                        conflict_details=unspec_warn,
                    )
                    extraction_warnings.append(unspec_warn)

        if not inclusion:
            missing_domains.append("inclusion_criteria")
        if not exclusion:
            missing_domains.append("exclusion_criteria")

        # ── 4. Schedule of Assessments extraction & optional Gemini semantic assist ─
        extraction_status = "extracted"
        extraction_notes = None
        if table_visits and len(table_visits) >= 3:
            visits = table_visits
            extraction_notes = f"Extracted {len(visits)} visits from structured SoA tables."
        else:
            soa_lines = sections.get("soa", [])
            visits = self._extract_visits(soa_lines, full_text)
            if len(visits) < 3 and len(full_text.strip()) >= 120:
                ai_data = self._try_gemini_semantic_extract(full_text, filename)
                if ai_data:
                    used_ai_visits = len(ai_data.get("visits") or []) > len(visits)
                    if used_ai_visits:
                        visits = ai_data["visits"]
                    if ai_data.get("title") and title.startswith("Uploaded Protocol"):
                        title = str(ai_data["title"])[:240]
                    if ai_data.get("phase") and phase == "Unspecified":
                        phase = str(ai_data["phase"])[:40]
                    if ai_data.get("indication") and indication == "Unspecified":
                        indication = str(ai_data["indication"])[:160]
                    if ai_data.get("inclusion_criteria") and not inclusion:
                        inclusion = ai_data["inclusion_criteria"]
                        missing_domains = [d for d in missing_domains if d != "inclusion_criteria"]
                    if ai_data.get("exclusion_criteria") and not exclusion:
                        exclusion = ai_data["exclusion_criteria"]
                        missing_domains = [d for d in missing_domains if d != "exclusion_criteria"]

                    def _apply_ai_criterion(
                        crit_id: str,
                        filter_key: str,
                        ai_val: Any,
                        existing_val: Any,
                        desc_fn,
                        param_name: str,
                        comparator: str,
                        unit: Optional[str] = None,
                        is_hard: bool = False,
                        ctype: str = "INCLUSION",
                    ):
                        if ai_val is None:
                            return
                        target_crit = next((c for c in structured_criteria if c.criterion_id == crit_id), None)
                        if target_crit and target_crit.validation_status == "AMBIGUOUS":
                            return
                        if any(
                            c.clinical_parameter == param_name and c.validation_status == "AMBIGUOUS"
                            for c in structured_criteria
                        ):
                            return
                        if existing_val is not None and existing_val == ai_val:
                            return
                        if existing_val is not None and existing_val != ai_val:
                            conflict_msg = (
                                f"Conflict between regex ({existing_val}) and Gemini AI ({ai_val}) for {crit_id}; human review required."
                            )
                            structured_filters.pop(filter_key, None)
                            if target_crit:
                                target_crit.criterion_type = "CONFLICT"
                                target_crit.threshold = None
                                target_crit.validation_status = "AMBIGUOUS"
                                target_crit.review_status = "AMBIGUOUS"
                                target_crit.conflict_details = conflict_msg
                                target_crit.extraction_confidence = None
                            extraction_warnings.append(conflict_msg)
                            return

                        structured_filters[filter_key] = ai_val
                        if target_crit:
                            target_crit.criterion_type = ctype
                            target_crit.threshold = ai_val
                            target_crit.comparator = comparator
                            target_crit.description = desc_fn(ai_val)
                            target_crit.source_type = "AI_EXTRACTED"
                            target_crit.extraction_method = "gemini_ai"
                            target_crit.extraction_confidence = None
                            target_crit.confidence_calibrated = False
                            target_crit.validation_status = "AI_EXTRACTED"
                            target_crit.review_status = "NEEDS_REVIEW"
                        else:
                            structured_criteria.append(
                                StructuredCriterion(
                                    criterion_id=crit_id,
                                    description=desc_fn(ai_val),
                                    criterion_type=ctype,
                                    clinical_parameter=param_name,
                                    comparator=comparator,
                                    threshold=ai_val,
                                    unit=unit,
                                    is_hard_rule=is_hard,
                                    source_type="AI_EXTRACTED",
                                    extraction_method="gemini_ai",
                                    extraction_confidence=None,
                                    confidence_calibrated=False,
                                    validation_status="AI_EXTRACTED",
                                    review_status="NEEDS_REVIEW",
                                )
                            )

                    _apply_ai_criterion(
                        "CRIT-EGFR", "min_egfr", ai_data.get("min_egfr"), structured_filters.get("min_egfr"),
                        lambda v: f"Renal clearance eGFR >= {int(v)} mL/min (AI-extracted)", "egfr_ml_min", ">=", "mL/min/1.73m2"
                    )
                    _apply_ai_criterion(
                        "CRIT-ECOG", "max_ecog", ai_data.get("max_ecog"), structured_filters.get("max_ecog"),
                        lambda v: f"ECOG Performance Status <= {v} (AI-extracted)", "ecog_score", "<="
                    )
                    _apply_ai_criterion(
                        "CRIT-AGE", "min_age", ai_data.get("min_age"), structured_filters.get("min_age"),
                        lambda v: f"Age >= {v} years (AI-extracted)", "age", ">=", "years"
                    )
                    _apply_ai_criterion(
                        "CRIT-MAX-AGE", "max_age", ai_data.get("max_age"), structured_filters.get("max_age"),
                        lambda v: f"Age <= {v} years (AI-extracted)", "age", "<=", "years"
                    )
                    _apply_ai_criterion(
                        "CRIT-CNS", "allow_stable_brain_mets", ai_data.get("allow_stable_brain_mets"), structured_filters.get("allow_stable_brain_mets"),
                        lambda v: (
                            "Untreated/active CNS metastases excluded (stable treated permitted; AI-extracted)"
                            if v
                            else "No active or stable CNS metastases (AI-extracted)"
                        ),
                        "has_active_brain_mets", "!=", is_hard=True, ctype="EXCLUSION"
                    )

                    if used_ai_visits or any(c.source_type == "AI_EXTRACTED" for c in structured_criteria):
                        extraction_status = "gemini_structured"
                        extraction_notes = (
                            f"Semantic extraction via Gemini ({ai_data.get('_used_model', 'gemini')}) parsed "
                            f"{len(visits)} visits from unstructured protocol text. AI-extracted criteria require human review before authoritative screening."
                        )

            if len(visits) < 3 and extraction_status != "gemini_structured":
                has_any_clinical_content = bool(
                    inclusion or exclusion or structured_filters or len(visits) > 0
                )
                if not has_any_clinical_content:
                    extraction_status = "extraction_failed"
                    extraction_notes = (
                        "No eligibility rules or Schedule of Assessments visits could be reliably extracted from this PDF. "
                        "No synthetic fallback rules were inserted; manual entry or OCR is required."
                    )
                else:
                    extraction_status = "partial_extraction"
                    extraction_notes = (
                        f"Extracted partial protocol data ({len(visits)} SoA visits detected; no fallback visits or missing criteria were fabricated). "
                        "Human review is required before using these criteria for screening."
                    )

        # Roll up explicit review flags and warnings without masking uncertainty
        has_conflicting = any(
            c.review_status == "AMBIGUOUS" or bool(c.conflict_details) for c in structured_criteria
        )
        has_unverified = (
            has_conflicting
            or len(missing_domains) > 0
            or extraction_status in {"gemini_structured", "partial_extraction", "ocr_required", "extraction_failed"}
            or any(
                c.review_status in {"NEEDS_REVIEW", "UNEXTRACTED", "AMBIGUOUS"}
                or c.source_type in {"AI_EXTRACTED", "UNKNOWN"}
                for c in structured_criteria
            )
        )
        if has_unverified:
            lead_warn = (
                "Some eligibility criteria could not be reliably extracted. "
                "Human review is required before using these criteria for screening."
            )
            if lead_warn not in extraction_warnings:
                extraction_warnings.insert(0, lead_warn)

        # ── 5. Compute honest burden (0.0 when no visits extracted) ───────────
        study_duration = self._estimate_duration(full_text, visits)
        burden_duration = min(156, max(4, study_duration)) if study_duration is not None else 52
        burden = burden_engine.calculate_protocol_burden(visits, burden_duration)

        # ── 6. Derive collision-resistant protocol_id ────────────────────────
        slug = re.sub(r"[^A-Z0-9]", "", filename.upper())[:8]
        content_hash = hashlib.sha256(file_bytes or full_text.encode("utf-8")).hexdigest()[:4].upper()
        protocol_id = f"PS-EXT-{slug or 'PDF'}-{datetime.now().strftime('%Y')}-{content_hash}"

        return ClinicalTrialProtocol(
            protocol_id=protocol_id,
            nct_id=self._extract_nct(full_text),
            title=title,
            phase=phase,
            indication=indication,
            study_duration_weeks=min(156, max(4, study_duration)) if study_duration is not None else None,
            target_enrollment=target_enrollment,
            visits=visits,
            eligibility=ProtocolEligibilityCriteria(
                inclusion_criteria=inclusion,
                exclusion_criteria=exclusion,
                structured_filters=structured_filters,
                criteria=structured_criteria,
                extraction_warnings=extraction_warnings,
                has_unverified_criteria=has_unverified,
                has_conflicting_criteria=has_conflicting,
                missing_required_domains=missing_domains,
            ),
            burden=burden,
            source_filename=filename,
            extracted_page_count=page_count,
            extraction_status=extraction_status,
            extraction_notes=extraction_notes,
        )

    # ── Section Segmentation ──────────────────────────────────────────────────

    def _segment_sections(self, lines: list[str]) -> dict[str, list[str]]:
        sections: dict[str, list[str]] = {
            "inclusion": [], "exclusion": [], "soa": [], "other": []
        }
        current = "other"

        for line in lines:
            norm = _normalize(line)
            if any(h in norm for h in INCLUSION_HEADERS):
                current = "inclusion"
                continue
            elif any(h in norm for h in EXCLUSION_HEADERS):
                current = "exclusion"
                continue
            elif any(h in norm for h in SOA_HEADERS):
                current = "soa"
                continue
            elif re.match(r"^\d+\.\d+\s+[A-Z]", line) or re.match(r"^section\s+\d+", norm):
                # New major section detected — reset to other
                current = "other"

            if line.strip():
                sections[current].append(line.strip())

        return sections

    # ── Eligibility Criteria ──────────────────────────────────────────────────

    def _extract_criteria_bullets(self, lines: list[str], kind: str) -> list[str]:
        criteria = []
        buffer = ""
        for line in lines[:80]:
            stripped = line.strip()
            if not stripped:
                if buffer:
                    criteria.append(buffer.strip())
                    buffer = ""
                continue
            if re.match(r"^(\d+[\.\)]\s+|[a-z][\.\)]\s+|[-•–▪]\s+)", stripped):
                if buffer:
                    criteria.append(buffer.strip())
                buffer = re.sub(r"^(\d+[\.\)]\s+|[a-z][\.\)]\s+|[-•–▪]\s+)", "", stripped)
            else:
                buffer = (buffer + " " + stripped).strip() if buffer else stripped

        if buffer:
            criteria.append(buffer.strip())

        criteria = [c for c in criteria if len(c) > 12 and not any(
            h in c.lower() for h in INCLUSION_HEADERS + EXCLUSION_HEADERS
        )]
        return criteria[:15]

    # ── Visit / SoA Extraction ────────────────────────────────────────────────

    def _extract_visits(self, soa_lines: list[str], full_text: str) -> list[ProtocolVisit]:
        visits: list[ProtocolVisit] = []
        visit_counter = 1
        week_counter = -2

        candidate_lines = soa_lines if len(soa_lines) >= 3 else full_text.splitlines()

        for idx, line in enumerate(candidate_lines):
            norm = _normalize(line)

            if re.match(r"^\s*(\d+[\.\)]|[-•*])", line) and any(kw in norm for kw in ["prior", "therapy", "eligible", "consent", "disease", "metastases", "autoimmune"]):
                continue

            is_visit_line = any(
                re.search(pat, norm) for pat in VISIT_HEADER_PATTERNS
            )
            if not is_visit_line:
                continue

            week_match = re.search(r"week\s*[-–]?\s*(\d+)", norm)
            cycle_match = re.search(r"c(\d+)\s*d(\d+)", norm)
            visit_num_match = re.search(r"visit\s*[-–]?\s*(\d+)", norm)

            if week_match:
                week_counter = int(week_match.group(1))
            elif cycle_match:
                cycle_num = int(cycle_match.group(1))
                week_counter = (cycle_num - 1) * 3
            elif visit_num_match:
                week_counter = (int(visit_num_match.group(1)) - 1) * 3
            else:
                week_counter += 3

            line_procs = _detect_procedures_in_line(line)
            if line_procs:
                proc_keys = line_procs
            else:
                next_context = " ".join(candidate_lines[idx:idx + 4])
                proc_keys = _detect_procedures_in_line(next_context)

            procedures = [
                AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG[k])
                for k in proc_keys
                if k in STANDARD_PROCEDURE_CATALOG
            ]

            clean_name = re.split(r"[:;–—]\s*(?:vital|safety|ecg|ct|mri|iv|pro|recist)", line, flags=re.IGNORECASE)[0].strip()
            visit_name = clean_name[:65] or f"Visit {visit_counter}"

            visits.append(ProtocolVisit(
                visit_id=f"V-{visit_counter:02d}",
                week_number=week_counter,
                visit_name=visit_name,
                procedures=procedures,
            ))
            visit_counter += 1

            if visit_counter > 20:
                break

        return visits

    # ── Metadata Extractors (never substitute fake clinical defaults) ─────────

    def _extract_title(self, lines: list[str], filename: str) -> str:
        for line in lines[:30]:
            stripped = line.strip()
            if len(stripped) > 25 and re.search(r"[Pp]hase|[Ss]tudy|[Tt]rial|[Rr]andomized|[Oo]pen-[Ll]abel", stripped):
                return stripped[:200]
        return f"Uploaded Protocol — {filename}"

    def _extract_phase(self, text: str) -> str:
        m = re.search(r"[Pp]hase\s+(I{1,3}V?|1|2|3|4|I\/II|II\/III)", text)
        if m:
            raw = m.group(1)
            map_ = {"1": "I", "2": "II", "3": "III", "4": "IV"}
            return f"Phase {map_.get(raw, raw)}"
        return "Unspecified"

    def _extract_indication(self, text: str) -> str:
        indications = [
            (r"non.small.cell lung", "Non-Small Cell Lung Cancer (NSCLC)"),
            (r"nsclc", "Non-Small Cell Lung Cancer (NSCLC)"),
            (r"triple.negative breast", "Triple-Negative Breast Cancer (TNBC)"),
            (r"tnbc", "Triple-Negative Breast Cancer (TNBC)"),
            (r"multiple myeloma", "Multiple Myeloma"),
            (r"myeloma", "Multiple Myeloma"),
            (r"diffuse large b", "Diffuse Large B-Cell Lymphoma (DLBCL)"),
            (r"hodgkin", "Hodgkin Lymphoma"),
            (r"colorectal", "Colorectal Cancer (CRC)"),
            (r"hepatocellular", "Hepatocellular Carcinoma (HCC)"),
            (r"renal cell", "Renal Cell Carcinoma (RCC)"),
            (r"bladder|urothelial", "Urothelial Carcinoma"),
            (r"ovarian", "Ovarian Cancer"),
            (r"pancreatic", "Pancreatic Ductal Adenocarcinoma"),
            (r"glioblastoma|gbm", "Glioblastoma Multiforme (GBM)"),
            (r"melanoma", "Melanoma"),
        ]
        text_lower = text[:8000].lower()
        for pattern, label in indications:
            if re.search(pattern, text_lower):
                return label
        return "Unspecified"

    def _extract_nct(self, text: str) -> Optional[str]:
        m = re.search(r"NCT\d{8}", text)
        return m.group(0) if m else None

    def _extract_enrollment(self, text: str) -> Optional[int]:
        patterns = [
            r"(\d{2,4})\s+(?:patients|subjects|participants)",
            r"target.*?(\d{2,4})\s+(?:enrolled|randomized)",
            r"sample\s+size.*?(\d{2,4})",
            r"\bn\s*=\s*(\d{2,4})\b",
        ]
        for pat in patterns:
            m = re.search(pat, text, re.IGNORECASE)
            if m:
                val = int(m.group(1))
                if 1 <= val <= 50000:
                    return val
        return None

    def _estimate_duration(self, text: str, visits: list[ProtocolVisit]) -> Optional[int]:
        if visits:
            max_week = max((v.week_number for v in visits), default=0)
            if max_week > 4:
                return max_week + 8
        m = re.search(r"(\d+)[-–\s]+week\s+(?:study|treatment|follow)", text, re.IGNORECASE)
        if m:
            return int(m.group(1))
        m = re.search(r"(\d+)\s+months?\s+(?:of\s+)?(?:study|treatment)", text, re.IGNORECASE)
        if m:
            return int(m.group(1)) * 4
        return None

    # ── Honest Unextracted / OCR-Required Outcome ────────────────────────────

    def _unextracted_protocol(
        self,
        filename: str,
        status: str = "extraction_failed",
        page_count: int = 0,
        reason: str = "",
    ) -> ClinicalTrialProtocol:
        burden = burden_engine.calculate_protocol_burden([], 52)
        warn = (
            reason
            or "Eligibility criteria and schedule of assessments could not be extracted from this PDF. Human review or OCR is required."
        )
        slug = re.sub(r"[^A-Z0-9]", "", filename.upper())[:8]
        content_hash = hashlib.sha256(f"{filename}:{status}:{reason}".encode("utf-8")).hexdigest()[:4].upper()
        return ClinicalTrialProtocol(
            protocol_id=f"PS-EXT-{slug or 'PDF'}-{datetime.now().strftime('%Y%m%d')}-{content_hash}",
            title=f"Uploaded Protocol — {filename}",
            phase="Unspecified",
            indication="Unspecified",
            study_duration_weeks=None,
            target_enrollment=None,
            visits=[],
            eligibility=ProtocolEligibilityCriteria(
                inclusion_criteria=[],
                exclusion_criteria=[],
                structured_filters={},
                criteria=[],
                extraction_warnings=[warn],
                has_unverified_criteria=True,
                has_conflicting_criteria=False,
                missing_required_domains=[
                    "age",
                    "ecog_score",
                    "egfr_ml_min",
                    "cancer_stage",
                    "cns_status",
                    "inclusion_criteria",
                    "exclusion_criteria",
                ],
            ),
            burden=burden,
            source_filename=filename,
            extracted_page_count=page_count,
            extraction_status=status,
            extraction_notes=warn,
        )

    def _fallback_protocol(self, filename: str, reason: str = "") -> ClinicalTrialProtocol:
        return self._unextracted_protocol(filename, status="extraction_failed", page_count=0, reason=reason)

    # ── Optional Semantic Extraction via Gemini API ──────────────────────────

    @staticmethod
    def _select_high_signal_excerpt(full_text: str, budget: int = 14000) -> str:
        """
        C-10 fix: Selects high-signal protocol sections across the entire document
        (including middle pages where Eligibility Criteria and Schedule of Assessments
        typically reside) instead of blindly slicing only the head and tail.
        """
        text = (full_text or "").strip()
        if len(text) <= budget:
            return text

        chunk_size = 1800
        chunks: list[tuple[int, str]] = [
            (i, text[i : i + chunk_size]) for i in range(0, len(text), chunk_size)
        ]
        if not chunks:
            return text[:budget]

        signal_weights: list[tuple[re.Pattern[str], int]] = [
            (re.compile(r"\binclusion\s+criteria\b|\bkey\s+inclusion\b", re.IGNORECASE), 12),
            (re.compile(r"\bexclusion\s+criteria\b|\bkey\s+exclusion\b", re.IGNORECASE), 12),
            (re.compile(r"\bschedule\s+of\s+(?:assessments|events|activities|procedures)\b|\bsoa\b", re.IGNORECASE), 12),
            (re.compile(r"\beligibility\b", re.IGNORECASE), 8),
            (re.compile(r"\bsynopsis\b|\bprotocol\s+summary\b|\bstudy\s+design\b", re.IGNORECASE), 6),
            (re.compile(r"\becog\b|\begfr\b|\bbilirubin\b|\bplatelets?\b|\bhemoglobin\b|\banc\b", re.IGNORECASE), 5),
            (re.compile(r"\bpd-l1\b|\begfr\s+(?:mutation|wild)|\bher2\b|\balk\b|\bkras\b|\bbcma\b", re.IGNORECASE), 5),
            (re.compile(r"\bweek\s+\d+\b|\bcycle\s+\d+\b|\bscreening\b|\bbiopsy\b|\bct\s+scan\b|\bmri\b", re.IGNORECASE), 4),
            (re.compile(r"\bbrain\s+metastas|\bcns\b|\bautoimmune\b|\bnyha\b", re.IGNORECASE), 4),
        ]

        selected_indices: set[int] = {0}  # Always retain title/synopsis start
        scored: list[tuple[int, int]] = []
        for idx, (_, chunk) in enumerate(chunks):
            if idx == 0:
                continue
            score = sum(weight for pat, weight in signal_weights if pat.search(chunk))
            # Mild preference for chunks containing multiple numeric thresholds / visit markers
            score += min(4, len(re.findall(r"\b(?:week|day|cycle)\s*\d+\b", chunk, re.IGNORECASE)))
            scored.append((score, idx))

        scored.sort(key=lambda item: (-item[0], item[1]))
        used = len(chunks[0][1])
        for score, idx in scored:
            if score <= 0 and len(selected_indices) >= 2:
                continue
            c_len = len(chunks[idx][1])
            if used + c_len + 16 > budget:
                continue
            selected_indices.add(idx)
            used += c_len + 16

        # If budget still has room and tail wasn't picked, include closing summary chunk
        last_idx = len(chunks) - 1
        if last_idx not in selected_indices and used + len(chunks[last_idx][1]) + 16 <= budget:
            selected_indices.add(last_idx)

        ordered = [chunks[i][1] for i in sorted(selected_indices)]
        return "\n...\n".join(ordered)[:budget]

    def _try_gemini_semantic_extract(self, full_text: str, filename: str) -> Optional[dict[str, Any]]:
        """
        Uses configured Gemini API to recover structured Schedule of Assessments & eligibility fields
        from unstructured PDF prose when deterministic table parsing finds < 3 visits.
        Returns None cleanly when Gemini is disabled or returns invalid structure.
        """
        try:
            from app.core.deid import redact_phi_with_report
            from app.engine.assistant_engine import (
                GeminiProviderError,
                _build_genai_client,
                _generate_with_model_fallback,
                get_gemini_model_candidates,
                is_gemini_configured,
            )
            if not is_gemini_configured():
                return None

            from google import genai
            from google.genai import types
        except Exception:
            return None

        excerpt = self._select_high_signal_excerpt(full_text, budget=14000)
        excerpt, redacted_cats = redact_phi_with_report(excerpt)
        if redacted_cats:
            logger.info("Redacted potential PHI categories before Gemini PDF extraction: %s", redacted_cats)

        allowed_keys = list(STANDARD_PROCEDURE_CATALOG.keys())
        prompt = (
            "Extract ONLY explicitly stated protocol facts from this clinical trial excerpt. "
            "Do NOT invent, assume, or default any numeric threshold, minimum age (such as 18), "
            "eGFR cutoff (such as 60), ECOG cutoff (such as 1), inclusion/exclusion criterion, or visit "
            "that is not explicitly written in the text. Return null or an empty array whenever omitted.\n"
            f"Filename: {filename}\n"
            f"Allowed procedure_keys ONLY from: {json.dumps(allowed_keys)}\n\n"
            "Return a single strict JSON object with keys:\n"
            '  "title": string or null,\n'
            '  "phase": string or null,\n'
            '  "indication": string or null,\n'
            '  "inclusion_criteria": array of verbatim/short strings (up to 8, empty if omitted),\n'
            '  "exclusion_criteria": array of verbatim/short strings (up to 8, empty if omitted),\n'
            '  "min_age": integer (0-120) or null (return null if not explicitly stated),\n'
            '  "max_age": integer (0-120) or null (return null if not explicitly stated),\n'
            '  "min_egfr": number (10-150) or null (return null if not explicitly stated),\n'
            '  "max_ecog": integer (0-4) or null (return null if not explicitly stated),\n'
            '  "allow_stable_brain_mets": boolean or null (return null if not explicitly stated),\n'
            '  "visits": array of up to 16 objects {"visit_name": string, "week_number": integer (-4 to 104), "procedure_keys": array of strings from allowed procedure_keys}\n\n'
            f"PROTOCOL EXCERPT:\n{excerpt}"
        )

        try:
            client = _build_genai_client(genai, types)
            primary_model = get_gemini_model_candidates()[0]
            response, used_model = _generate_with_model_fallback(
                client,
                primary_model=primary_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.0,
                    max_output_tokens=2048,
                    response_mime_type="application/json",
                ),
            )
            raw_text = (getattr(response, "text", None) or "").strip()
            if not raw_text:
                return None
            payload = json.loads(raw_text)
            if not isinstance(payload, dict):
                return None

            raw_visits = payload.get("visits") or []
            parsed_visits: list[ProtocolVisit] = []
            for idx, v_obj in enumerate(raw_visits[:20], start=1):
                if not isinstance(v_obj, dict):
                    continue
                v_name = str(v_obj.get("visit_name") or "").strip()[:80]
                if not v_name:
                    continue
                try:
                    wk = max(-4, min(104, int(v_obj.get("week_number", (idx - 1) * 3))))
                except (TypeError, ValueError):
                    wk = max(-4, min(104, (idx - 1) * 3))
                raw_keys = v_obj.get("procedure_keys") or []
                procs: list[AssessmentProcedure] = []
                for pk in raw_keys:
                    k = str(pk).strip()
                    if k in STANDARD_PROCEDURE_CATALOG and not any(p.name == STANDARD_PROCEDURE_CATALOG[k]["name"] for p in procs):
                        procs.append(AssessmentProcedure(**STANDARD_PROCEDURE_CATALOG[k]))
                parsed_visits.append(
                    ProtocolVisit(
                        visit_id=f"V-{idx:02d}",
                        week_number=wk,
                        visit_name=v_name,
                        procedures=procs,
                    )
                )

            def _bound_float(val: Any, lo: float, hi: float) -> Optional[float]:
                try:
                    if val is None:
                        return None
                    f = float(val)
                    return f if lo <= f <= hi else None
                except (TypeError, ValueError):
                    return None

            def _bound_int(val: Any, lo: int, hi: int) -> Optional[int]:
                try:
                    if val is None:
                        return None
                    n = int(val)
                    return n if lo <= n <= hi else None
                except (TypeError, ValueError):
                    return None

            min_age = _bound_int(payload.get("min_age"), 0, 120)
            max_age = _bound_int(payload.get("max_age"), 0, 120)
            min_egfr = _bound_float(payload.get("min_egfr"), 10.0, 150.0)
            max_ecog = _bound_int(payload.get("max_ecog"), 0, 4)
            allow_cns = payload.get("allow_stable_brain_mets") if isinstance(payload.get("allow_stable_brain_mets"), bool) else None
            inc_list = [str(x).strip() for x in (payload.get("inclusion_criteria") or []) if str(x).strip()][:8]
            exc_list = [str(x).strip() for x in (payload.get("exclusion_criteria") or []) if str(x).strip()][:8]

            if not parsed_visits and not any(
                v is not None for v in (min_age, max_age, min_egfr, max_ecog, allow_cns)
            ) and not inc_list and not exc_list:
                return None

            return {
                "_used_model": used_model,
                "title": str(payload.get("title")).strip() if payload.get("title") else None,
                "phase": str(payload.get("phase")).strip() if payload.get("phase") else None,
                "indication": str(payload.get("indication")).strip() if payload.get("indication") else None,
                "inclusion_criteria": inc_list,
                "exclusion_criteria": exc_list,
                "min_age": min_age,
                "max_age": max_age,
                "min_egfr": min_egfr,
                "max_ecog": max_ecog,
                "allow_stable_brain_mets": allow_cns,
                "visits": parsed_visits,
            }
        except GeminiProviderError as exc:
            logger.info("Gemini semantic PDF extraction unavailable (category=%s); using deterministic fallback.", exc.category)
            return None
        except (ValueError, TypeError) as exc:
            logger.info("Gemini semantic PDF extraction returned malformed payload (%s); using deterministic fallback.", type(exc).__name__)
            return None
        except Exception as exc:
            logger.info("Gemini semantic PDF extraction unavailable (%s); using deterministic fallback.", type(exc).__name__)
            return None
