"""
Text chunking service with automatic document-type detection.

Supported document types and their strategies:

  DocType          Strategy
  ───────────────  ──────────────────────────────────────────────────────
  FAQ              Group each Q&A pair as an atomic unit
  LEGAL_POLICY     Group numbered clauses with all their sub-items
  CV_RESUME        Split by section header (Experience, Education, etc.)
  ACADEMIC         Split by paper section (Abstract, Intro, Methods, …)
  TECHNICAL        Split by section; protect code blocks and step blocks
  TABLE_HEAVY      Keep every [TABLE]…[/TABLE] block intact; split prose
  GENERAL_PROSE    Split by heading; recursive character split as fallback

Pipeline (all types):
  1. Regex preprocessing  – normalise whitespace, quotes, hyphens
  2. Classify document type
  3. Extract logical groups using the type-specific splitter
  4. Over-long groups → RecursiveCharacterTextSplitter (or plain fallback)
  5. Under-size adjacent chunks → merge
  6. Optional spaCy sentence-boundary pre-pass (prose / academic only)
"""

import logging
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from django.conf import settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Optional dependencies
# ---------------------------------------------------------------------------

try:
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    LANGCHAIN_AVAILABLE = True
except ImportError:
    RecursiveCharacterTextSplitter = None
    LANGCHAIN_AVAILABLE = False

try:
    import spacy

    try:
        _nlp = spacy.load("en_core_web_sm")
        SPACY_MODEL_AVAILABLE = True
    except OSError:
        _nlp = None
        SPACY_MODEL_AVAILABLE = False
except ImportError:
    spacy = None
    _nlp = None
    SPACY_MODEL_AVAILABLE = False


# ---------------------------------------------------------------------------
# Document type enum
# ---------------------------------------------------------------------------


class DocType(str, Enum):
    FAQ = "faq"
    LEGAL_POLICY = "legal_policy"
    CV_RESUME = "cv_resume"
    ACADEMIC = "academic"
    TECHNICAL = "technical"
    FINANCIAL = "financial"
    TABLE_HEAVY = "table_heavy"
    GENERAL_PROSE = "general_prose"


# Per-type chunk size hints (chars).  Callers may override via chunk_size arg.
_TYPE_CHUNK_SIZE: Dict[DocType, int] = {
    DocType.FAQ: 500,
    DocType.LEGAL_POLICY: 800,
    DocType.CV_RESUME: 500,
    DocType.ACADEMIC: 800,
    DocType.TECHNICAL: 600,
    DocType.FINANCIAL: 700,
    DocType.TABLE_HEAVY: 900,
    DocType.GENERAL_PROSE: 600,
}

_TYPE_CHUNK_OVERLAP: Dict[DocType, int] = {
    DocType.FAQ: 30,
    DocType.LEGAL_POLICY: 120,
    DocType.CV_RESUME: 60,
    DocType.ACADEMIC: 150,
    DocType.TECHNICAL: 100,
    DocType.FINANCIAL: 100,
    DocType.TABLE_HEAVY: 80,
    DocType.GENERAL_PROSE: 120,
}

_MIN_CHUNK_CHARS = 200

# ---------------------------------------------------------------------------
# Compiled regex patterns
# ---------------------------------------------------------------------------

# Function words / pronouns / conjunctions that open sentences, never headings.
# Kept narrow — subject nouns (Employee, Team, Females) are excluded because
# they can legitimately start a heading ("Employee Benefits and Perks").
_SENTENCE_STARTER_RE = re.compile(
    r"^(?:there|when|where|while|if|in|as|all|for|to|we|the|a|an|this|that|"
    r"it|its|our|their|your|my|he|she|they|you|i|by|at|on|of|with|from|"
    r"however|although|because|since|after|before|during|between|each|every|"
    r"some|any|no|not|please|note|see|also|therefore|thus|ideally|generally|"
    r"typically|additionally|furthermore|moreover)\b",
    re.IGNORECASE,
)

# Auxiliary / linking verbs — if any appear within the first 3 words of a line,
# the line is a sentence (e.g. "Everyone IS reviewed"), not a section header.
_EARLY_VERB_RE = re.compile(
    r"^(?:\S+\s+)?(?:is|are|was|were|has|have|had|do|does|did|"
    r"will|would|should|can|could|may|might|shall|"
    r"get|gets|got|don't|doesn't|isn't|aren't|wasn't|weren't)\b",
    re.IGNORECASE,
)

# FAQ / numbered-question patterns
_QA_NUMBER_RE = re.compile(
    r"^\s*(?:"
    r"\d{1,3}[\.\)]\s+"         # 1. or 1)
    r"|[a-zA-Z][\.\)]\s+"       # a. or a)
    r"|Q\d*[\.:]\s*"            # Q: or Q1:
    r"|Question\s*\d*[\.:]\s*"  # Question: or Question 1:
    r")",
    re.IGNORECASE,
)

# Legal sub-clause patterns  e.g.  a)  b.  (i)  (ii)
_LEGAL_SUBCLAUSE_RE = re.compile(
    r"^\s*(?:[a-z][\.\)]\s+|\([ivxlIVXL]+\)\s+)",
)

# Legal parent-clause patterns  e.g.  1.  2.  3.
_LEGAL_CLAUSE_RE = re.compile(r"^\s*\d{1,2}[\.\)]\s+")

# Legal signal words
_LEGAL_SIGNALS_RE = re.compile(
    r"\b(?:shall|herein|hereof|notwithstanding|whereas|indemnif|injunctive|"
    r"termination|remedies|breach|covenant|NDA|non[-\s]?compete|clause|"
    r"pursuant|obligations?|enforceable|waiver|arbitration)\b",
    re.IGNORECASE,
)

# Heading patterns for prose documents
_HEADING_PATTERNS = (
    re.compile(r"^[A-Z][A-Za-z0-9 &/,\-]{3,80}$"),
    re.compile(r"^\d{1,2}[\.\)]\s+[A-Z][A-Za-z0-9 &/,\-]{3,80}$"),
)

# Academic section headers
_ACADEMIC_SECTIONS = re.compile(
    r"^(?:abstract|introduction|background|related work|literature review|"
    r"methodology|methods?|materials? and methods?|experimental setup|"
    r"results?|findings?|discussion|conclusion|future work|"
    r"acknowledgements?|references?|appendix|limitations?)[\s:]*$",
    re.IGNORECASE,
)

# CV / resume section headers
_CV_SECTIONS = re.compile(
    r"^(?:summary|objective|profile|education|experience|work experience|"
    r"employment|skills?|technical skills?|certifications?|projects?|"
    r"awards?|publications?|languages?|interests?|references?|"
    r"volunteering?|extracurricular)[\s:]*$",
    re.IGNORECASE,
)

# Technical doc signals
_TECH_SIGNALS_RE = re.compile(
    r"(?:```|def\s+\w+\s*\(|function\s+\w+|class\s+\w+\s*[:\{]|"
    r"Step\s+\d+[:.]|Note:|Warning:|Tip:|Important:|API\s+endpoint|"
    r"GET\s+/|POST\s+/|PUT\s+/|DELETE\s+/|\$\s+\w)",
    re.IGNORECASE,
)

# CV date range signals
_CV_DATE_RE = re.compile(
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}"
    r"|\b\d{4}\s*[-–]\s*(?:\d{4}|present|current)\b",
    re.IGNORECASE,
)

# Financial signals
_FINANCIAL_SIGNALS_RE = re.compile(
    r"(?:\$[\d,]+|\d+\s*%|(?:Q[1-4]|H[12])\s+\d{4}|FY\s*\d{4}|"
    r"\bEBITDA\b|\bRevenue\b|\bNet\s+(?:income|loss|profit)\b|"
    r"\bshares?\b.*\bstock\b|\bquarterly\b|\bannual\s+report\b|"
    r"\bbalance\s+sheet\b|\bcash\s+flow\b|\bincome\s+statement\b|"
    r"\bearnings\s+per\s+share\b|\bdividend\b|\bfiscal\b)",
    re.IGNORECASE,
)

# Financial section headers
_FINANCIAL_SECTIONS = re.compile(
    r"^(?:executive\s+summary|financial\s+highlights?|"
    r"(?:consolidated\s+)?(?:balance\s+sheet|income\s+statement|"
    r"statement\s+of\s+(?:cash\s+flows?|operations?|earnings?)|"
    r"profit\s+(?:and|&)\s+loss)|notes?\s+to\s+(?:the\s+)?financial|"
    r"(?:revenue|expense|operating)\s+(?:overview|summary|breakdown)|"
    r"segment\s+(?:results?|performance)|risk\s+factors?|"
    r"management\s+(?:discussion|report)|auditor.s\s+report|"
    r"(?:key\s+)?financial\s+(?:data|metrics?|ratios?))[\s:]*$",
    re.IGNORECASE,
)

# Table block marker (from pdf_extractor.py)
_TABLE_BLOCK_RE = re.compile(r"\[TABLE\].*?\[/TABLE\]", re.DOTALL)


# ---------------------------------------------------------------------------
# Public data structures
# ---------------------------------------------------------------------------


@dataclass
class TextChunk:
    content: str
    chunk_index: int
    metadata: Dict[str, Any]


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def chunk_text(
    text: str,
    chunk_size: Optional[int] = None,
    chunk_overlap: Optional[int] = None,
    preserve_sentences: bool = True,
    doc_type: Optional[str] = None,
) -> List[TextChunk]:
    """
    Chunk *text* for embedding, choosing the best strategy for the document type.

    Args:
        text:               Raw extracted text (already pre-processed is fine).
        chunk_size:         Override the per-type default chunk size (chars).
        chunk_overlap:      Override the per-type default overlap (chars).
        preserve_sentences: Run spaCy sentence-boundary pre-pass when available.
        doc_type:           Force a specific DocType string (skips auto-detection).

    Returns:
        List[TextChunk] ordered by position in the original document.
    """
    if not text or not text.strip():
        return []

    normalized = preprocess_text(text)

    # Detect or accept the document type
    detected: DocType = (
        DocType(doc_type) if doc_type and doc_type in DocType._value2member_map_
        else _classify_document(normalized)
    )

    # Resolve chunk size / overlap
    effective_chunk_size = int(
        chunk_size
        or getattr(settings, "CHUNK_SIZE", None)
        or _TYPE_CHUNK_SIZE[detected]
    )
    effective_overlap = int(
        chunk_overlap
        or getattr(settings, "CHUNK_OVERLAP", None)
        or _TYPE_CHUNK_OVERLAP[detected]
    )
    effective_overlap = max(0, min(effective_overlap, effective_chunk_size - 1))

    logger.debug(
        "DocType=%s  chunk_size=%d  overlap=%d",
        detected.value,
        effective_chunk_size,
        effective_overlap,
    )

    # Extract logical groups using the type-specific splitter
    groups: List[Tuple[str, str]] = _split_by_type(normalized, detected)

    # Build final chunk list
    all_chunks: List[TextChunk] = []
    chunk_index = 0

    use_spacy = preserve_sentences and SPACY_MODEL_AVAILABLE and detected in (
        DocType.GENERAL_PROSE,
        DocType.ACADEMIC,
        DocType.LEGAL_POLICY,
    )

    for group_title, group_text in groups:
        group_text = group_text.strip()
        if not group_text:
            continue

        if use_spacy:
            group_text = _sentence_preserve_prepass(group_text)

        if len(group_text) <= effective_chunk_size:
            raw_chunks = [group_text]
        else:
            raw_chunks = _split_group(
                group_text,
                effective_chunk_size,
                effective_overlap,
                detected,
            )

        for local_index, chunk in enumerate(raw_chunks):
            if not chunk or not chunk.strip():
                continue
            all_chunks.append(
                TextChunk(
                    content=chunk,
                    chunk_index=chunk_index,
                    metadata={
                        "doc_type": detected.value,
                        "chunk_method": "recursive",
                        "spacy_preserved": use_spacy,
                        "section_title": group_title,
                        "section_chunk_index": local_index,
                    },
                )
            )
            chunk_index += 1

    all_chunks = _merge_small_chunks(all_chunks, effective_chunk_size)
    return all_chunks


# ---------------------------------------------------------------------------
# Document type classification
# ---------------------------------------------------------------------------


def _classify_document(text: str) -> DocType:
    """
    Inspect the first ~3000 chars + full text statistics to choose a DocType.

    Priority order (highest confidence first):
      TABLE_HEAVY > FAQ (disambiguated from legal) > LEGAL_POLICY >
      CV_RESUME > ACADEMIC > TECHNICAL > GENERAL_PROSE
    """
    head = text[:3000]
    lines = text.split("\n")

    # ── TABLE_HEAVY ──────────────────────────────────────────────────────────
    table_blocks = _TABLE_BLOCK_RE.findall(text)
    table_chars = sum(len(b) for b in table_blocks)
    if table_chars > 0 and table_chars / max(len(text), 1) > 0.25:
        return DocType.TABLE_HEAVY

    # Count legal signals early — used to disambiguate legal-numbered vs FAQ
    legal_hits = len(_LEGAL_SIGNALS_RE.findall(head))

    # ── FINANCIAL ─────────────────────────────────────────────────────────────
    financial_hits = len(_FINANCIAL_SIGNALS_RE.findall(head))
    financial_section_hits = sum(
        1 for ln in lines[:80] if _FINANCIAL_SECTIONS.match(ln.strip())
    )
    if financial_hits >= 5 or financial_section_hits >= 2:
        return DocType.FINANCIAL

    # ── FAQ (numbered Q&A, not legal) ────────────────────────────────────────
    qa_hits = sum(1 for ln in lines if _QA_NUMBER_RE.match(ln.strip()))
    if qa_hits >= 3 and legal_hits < 4:
        return DocType.FAQ

    # ── LEGAL_POLICY ─────────────────────────────────────────────────────────
    clause_hits = sum(1 for ln in lines if _LEGAL_CLAUSE_RE.match(ln.strip()))
    subclause_hits = sum(1 for ln in lines if _LEGAL_SUBCLAUSE_RE.match(ln.strip()))
    if legal_hits >= 3 or (clause_hits >= 2 and subclause_hits >= 2):
        return DocType.LEGAL_POLICY

    # ── CV / RESUME ───────────────────────────────────────────────────────────
    cv_section_hits = sum(
        1 for ln in lines[:60] if _CV_SECTIONS.match(ln.strip())
    )
    date_hits = len(_CV_DATE_RE.findall(head))
    if cv_section_hits >= 2 or (cv_section_hits >= 1 and date_hits >= 3):
        return DocType.CV_RESUME

    # ── ACADEMIC ─────────────────────────────────────────────────────────────
    academic_hits = sum(
        1 for ln in lines[:80] if _ACADEMIC_SECTIONS.match(ln.strip())
    )
    if academic_hits >= 2:
        return DocType.ACADEMIC

    # ── TECHNICAL ────────────────────────────────────────────────────────────
    tech_hits = len(_TECH_SIGNALS_RE.findall(head))
    if tech_hits >= 3:
        return DocType.TECHNICAL

    return DocType.GENERAL_PROSE


# ---------------------------------------------------------------------------
# Strategy router
# ---------------------------------------------------------------------------


def _split_by_type(
    text: str, doc_type: DocType
) -> List[Tuple[str, str]]:
    """Return (section_title, section_text) pairs using the correct strategy."""
    if doc_type == DocType.FAQ:
        return _split_faq_pairs(text)
    if doc_type == DocType.LEGAL_POLICY:
        return _split_legal_clauses(text)
    if doc_type == DocType.CV_RESUME:
        return _split_cv_sections(text)
    if doc_type == DocType.ACADEMIC:
        return _split_academic_sections(text)
    if doc_type == DocType.TECHNICAL:
        return _split_technical_sections(text)
    if doc_type == DocType.FINANCIAL:
        return _split_financial_sections(text)
    if doc_type == DocType.TABLE_HEAVY:
        return _split_table_aware(text)
    # GENERAL_PROSE fallthrough
    return _split_sections(text)


# ---------------------------------------------------------------------------
# FAQ splitter
# ---------------------------------------------------------------------------


def _is_faq_section_header(line: str) -> bool:
    """
    Decide whether a non-numbered line inside FAQ content is a section header
    (like "Competency Framework and Salary review") vs ordinary body text
    (like "There is no concept of travel allowance in societies...").

    Stricter than _looks_like_heading — that function is designed for prose
    docs and fires on almost any capitalised sentence.  Here we need to avoid
    false-flushing mid-answer paragraphs.

    Rules (all must pass):
      1. Length: 4–70 chars  (section titles are short; long lines are prose)
      2. Word count: 2–8 words  (titles are concise)
      3. No ending punctuation  (sentences end with . ? ! ; :)
      4. Does NOT start with a common sentence-opener (There, When, We, If…)
      5. At least one Title-Case word among the first three words
         (genuine headings almost always have a capitalised keyword)
    """
    stripped = line.strip()
    if not stripped:
        return False
    if len(stripped) < 4 or len(stripped) > 70:
        return False
    if stripped.endswith((".", "?", "!", ";", ",")):
        return False

    words = stripped.split()
    if len(words) < 2 or len(words) > 8:
        return False

    # Reject function-word sentence starters ("There is...", "When the...", etc.)
    if _SENTENCE_STARTER_RE.match(stripped):
        return False

    # Reject lines where a verb appears in the first 3 words
    # ("Everyone IS reviewed", "Salary decisions ARE no longer...")
    if _EARLY_VERB_RE.match(stripped):
        return False

    # Reuse _looks_like_heading as a character-set gate:
    # it requires only [A-Za-z0-9 &/,\-] — so lines with apostrophes
    # ("don't", "isn't", "one's") or other prose punctuation are rejected here.
    if not _looks_like_heading(stripped):
        return False

    # At least one of the first 3 words must be Title Case (starts uppercase,
    # has a lowercase letter — avoids matching ALL-CAPS noise lines)
    title_case_count = sum(
        1 for w in words[:3]
        if w and w[0].isupper() and any(c.islower() for c in w)
    )
    return title_case_count >= 1


def _split_faq_pairs(text: str) -> List[Tuple[str, str]]:
    """
    Keep each numbered Q&A pair as one atomic group.

    Handles embedded section headers (e.g. "Competency Framework and Salary
    review") that appear between questions.  These are NOT numbered, so the
    old code absorbed them into the preceding answer.

    New behaviour:
      - A section-header line flushes the current Q&A and is held as
        *pending context*.
      - The pending context is prepended to the NEXT question so that
        retrieval still sees which section a question belongs to.

    Example — given:
        FAQ Document Travel Allowance           ← section header (doc title)
        1. Why do females get travel allowance? ← Q1 starts; title prepended
        [answer]
        Competency Framework and Salary review  ← section header → pending
        2. Why isn't salary reviewed quarterly? ← Q2 starts; header prepended
        [answer]
        3. Is salary reviewed after probation?  ← Q3 (no new header → no prefix)

    Produces:
        Q1 → "FAQ Document Travel Allowance\n1. Why do females..."
        Q2 → "Competency Framework and Salary review\n2. Why isn't salary..."
        Q3 → "3. Is salary reviewed..."
    """
    lines = text.split("\n")
    pairs: List[Tuple[str, List[str]]] = []
    current_lines: List[str] = []
    pair_count = 0
    pending_section: Optional[str] = None  # section header waiting for next Q

    for line in lines:
        stripped = line.strip()

        # ── New numbered question ────────────────────────────────────────────
        if _QA_NUMBER_RE.match(stripped):
            # Flush the previous Q&A group
            if current_lines and any(ln.strip() for ln in current_lines):
                pair_count += 1
                pairs.append((f"Q{pair_count}", current_lines))

            # Start the new group, optionally prefixed with the section header
            current_lines = []
            if pending_section:
                current_lines.append(pending_section)
                pending_section = None
            current_lines.append(line)

        # ── Embedded section header (not a numbered question) ────────────────
        elif _is_faq_section_header(stripped):
            # Flush the current Q&A (if any content accumulated)
            if current_lines and any(ln.strip() for ln in current_lines):
                pair_count += 1
                pairs.append((f"Q{pair_count}", current_lines))
                current_lines = []
            # Hold this header; it will be prepended to the next question
            pending_section = stripped

        # ── Regular answer / body line ───────────────────────────────────────
        else:
            current_lines.append(line)

    # Flush any remaining content
    if current_lines and any(ln.strip() for ln in current_lines):
        pair_count += 1
        pairs.append((f"Q{pair_count}", current_lines))

    return [
        (title, "\n".join(body).strip())
        for title, body in pairs
        if any(ln.strip() for ln in body)
    ]


# ---------------------------------------------------------------------------
# Legal / Policy splitter
# ---------------------------------------------------------------------------


def _split_legal_clauses(text: str) -> List[Tuple[str, str]]:
    """
    Group top-level numbered clauses together with ALL their sub-items.

    e.g.  "1. ..." with "a." "b." "c." beneath it → one group.
    Short adjacent top-level clauses (< 300 chars) are merged with the next.
    """
    lines = text.split("\n")
    groups: List[Tuple[str, List[str]]] = []
    current_title = "Preamble"
    current_lines: List[str] = []

    for line in lines:
        stripped = line.strip()

        # A new top-level clause starts a new group
        if _LEGAL_CLAUSE_RE.match(stripped) and not _LEGAL_SUBCLAUSE_RE.match(stripped):
            if any(ln.strip() for ln in current_lines):
                groups.append((current_title, current_lines))
            current_title = stripped[:60] or f"Clause"
            current_lines = [line]
        else:
            current_lines.append(line)

    if any(ln.strip() for ln in current_lines):
        groups.append((current_title, current_lines))

    # Merge very short groups (likely preamble / single-sentence clauses)
    merged: List[Tuple[str, str]] = []
    buffer_title = ""
    buffer_lines: List[str] = []

    for title, body_lines in groups:
        body = "\n".join(body_lines).strip()
        if buffer_lines and len("\n".join(buffer_lines)) + len(body) < 300:
            buffer_lines.extend([""] + body_lines)
        else:
            if buffer_lines:
                merged.append((buffer_title, "\n".join(buffer_lines).strip()))
            buffer_title = title
            buffer_lines = list(body_lines)

    if buffer_lines:
        merged.append((buffer_title, "\n".join(buffer_lines).strip()))

    return [(t, b) for t, b in merged if b]


# ---------------------------------------------------------------------------
# CV / Resume splitter
# ---------------------------------------------------------------------------


def _split_cv_sections(text: str) -> List[Tuple[str, str]]:
    """Split on recognised CV section headers (Experience, Education, etc.)."""
    lines = text.split("\n")
    sections: List[Tuple[str, List[str]]] = []
    current_title = "Header"
    current_lines: List[str] = []

    for line in lines:
        stripped = line.strip()
        if _CV_SECTIONS.match(stripped) and stripped:
            if any(ln.strip() for ln in current_lines):
                sections.append((current_title, current_lines))
            current_title = stripped
            current_lines = []
        else:
            current_lines.append(line)

    if any(ln.strip() for ln in current_lines):
        sections.append((current_title, current_lines))

    return [
        (title, "\n".join(body).strip())
        for title, body in sections
        if any(ln.strip() for ln in body)
    ] or [("General", text)]


# ---------------------------------------------------------------------------
# Academic splitter
# ---------------------------------------------------------------------------


def _split_academic_sections(text: str) -> List[Tuple[str, str]]:
    """Split on standard academic section headers."""
    lines = text.split("\n")
    sections: List[Tuple[str, List[str]]] = []
    current_title = "Title / Abstract Header"
    current_lines: List[str] = []

    for line in lines:
        stripped = line.strip()
        if _ACADEMIC_SECTIONS.match(stripped) and stripped:
            if any(ln.strip() for ln in current_lines):
                sections.append((current_title, current_lines))
            current_title = stripped
            current_lines = []
        else:
            current_lines.append(line)

    if any(ln.strip() for ln in current_lines):
        sections.append((current_title, current_lines))

    return [
        (title, "\n".join(body).strip())
        for title, body in sections
        if any(ln.strip() for ln in body)
    ] or [("General", text)]


# ---------------------------------------------------------------------------
# Technical docs splitter  (preserve code blocks as atomic units)
# ---------------------------------------------------------------------------

_CODE_FENCE_RE = re.compile(r"^```")


def _split_technical_sections(text: str) -> List[Tuple[str, str]]:
    """
    Split by generic headings.  Code fences (```...```) are kept as one block
    and never boundary-split.  The block is included in the section it starts in.
    """
    lines = text.split("\n")
    sections: List[Tuple[str, List[str]]] = []
    current_title = "General"
    current_lines: List[str] = []
    inside_code = False

    for line in lines:
        stripped = line.strip()

        if _CODE_FENCE_RE.match(stripped):
            inside_code = not inside_code
            current_lines.append(line)
            continue

        if not inside_code and _looks_like_heading(stripped):
            if any(ln.strip() for ln in current_lines):
                sections.append((current_title, current_lines))
            current_title = stripped
            current_lines = []
        else:
            current_lines.append(line)

    if inside_code or any(ln.strip() for ln in current_lines):
        sections.append((current_title, current_lines))

    return [
        (title, "\n".join(body).strip())
        for title, body in sections
        if any(ln.strip() for ln in body)
    ] or [("General", text)]


# ---------------------------------------------------------------------------
# Financial report splitter
# ---------------------------------------------------------------------------


def _split_financial_sections(text: str) -> List[Tuple[str, str]]:
    """
    Split financial reports on standard section headers AND protect
    [TABLE]…[/TABLE] blocks (balance sheets, income statements, etc.).

    Strategy: section-based split first, then table blocks inside each
    section are kept atomic when the section is further split.
    """
    lines = text.split("\n")
    sections: List[Tuple[str, List[str]]] = []
    current_title = "Overview"
    current_lines: List[str] = []

    for line in lines:
        stripped = line.strip()
        if (_FINANCIAL_SECTIONS.match(stripped) or _looks_like_heading(stripped)) and stripped:
            if any(ln.strip() for ln in current_lines):
                sections.append((current_title, current_lines))
            current_title = stripped
            current_lines = []
        else:
            current_lines.append(line)

    if any(ln.strip() for ln in current_lines):
        sections.append((current_title, current_lines))

    return [
        (title, "\n".join(body).strip())
        for title, body in sections
        if any(ln.strip() for ln in body)
    ] or [("General", text)]


# ---------------------------------------------------------------------------
# Table-aware splitter
# ---------------------------------------------------------------------------


def _split_table_aware(text: str) -> List[Tuple[str, str]]:
    """
    Separate [TABLE]…[/TABLE] blocks from surrounding prose.

    Each table becomes its own group (never split internally).
    Prose segments between tables are split by heading as usual.
    """
    segments: List[Tuple[str, str]] = []
    last_end = 0
    table_index = 0

    for match in _TABLE_BLOCK_RE.finditer(text):
        # Prose before this table
        prose = text[last_end : match.start()].strip()
        if prose:
            segments.extend(_split_sections(prose))

        table_index += 1
        segments.append((f"Table {table_index}", match.group()))
        last_end = match.end()

    # Remaining prose after last table
    trailing = text[last_end:].strip()
    if trailing:
        segments.extend(_split_sections(trailing))

    return segments or [("General", text)]


# ---------------------------------------------------------------------------
# General prose section splitter  (original logic, unchanged)
# ---------------------------------------------------------------------------


def _split_sections(text: str) -> List[Tuple[str, str]]:
    """Split prose documents into topical sections by heading."""
    lines = text.split("\n")
    sections: List[Tuple[str, List[str]]] = []
    current_title = "General"
    current_lines: List[str] = []

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            current_lines.append("")
            continue

        if _looks_like_heading(line):
            if any(ln.strip() for ln in current_lines):
                sections.append((current_title, current_lines))
            current_title = line
            current_lines = []
            continue

        current_lines.append(raw_line)

    if any(ln.strip() for ln in current_lines):
        sections.append((current_title, current_lines))

    if not sections:
        return [("General", text)]

    return [(title, "\n".join(body).strip()) for title, body in sections]


def _looks_like_heading(line: str) -> bool:
    """Heuristic for detecting section headings in prose documents."""
    if len(line) < 4 or len(line) > 90:
        return False
    if line.endswith(("?", ".", ",", ";", ":")):
        return False
    return any(pat.match(line) for pat in _HEADING_PATTERNS)


# ---------------------------------------------------------------------------
# Group splitting (over-long groups → smaller chunks)
# ---------------------------------------------------------------------------


def _split_group(
    text: str,
    chunk_size: int,
    chunk_overlap: int,
    doc_type: DocType,
) -> List[str]:
    """
    Split a group that is longer than chunk_size.

    For TABLE_HEAVY, table blocks are always kept intact even if they exceed
    chunk_size (splitting a table is worse than an oversized chunk).
    """
    if doc_type in (DocType.TABLE_HEAVY, DocType.FINANCIAL) and _TABLE_BLOCK_RE.search(text):
        # Never split inside a table block; split only prose portions
        parts: List[str] = []
        last = 0
        for match in _TABLE_BLOCK_RE.finditer(text):
            prose_before = text[last : match.start()].strip()
            if prose_before:
                parts.extend(
                    _recursive_or_fallback(prose_before, chunk_size, chunk_overlap)
                )
            parts.append(match.group())  # table kept whole
            last = match.end()
        tail = text[last:].strip()
        if tail:
            parts.extend(_recursive_or_fallback(tail, chunk_size, chunk_overlap))
        return parts

    return _recursive_or_fallback(text, chunk_size, chunk_overlap)


def _recursive_or_fallback(
    text: str, chunk_size: int, chunk_overlap: int
) -> List[str]:
    if LANGCHAIN_AVAILABLE:
        return _chunk_with_recursive_splitter(text, chunk_size, chunk_overlap)
    return _chunk_with_fallback(text, chunk_size, chunk_overlap)


# ---------------------------------------------------------------------------
# Small-chunk merging
# ---------------------------------------------------------------------------


def _merge_small_chunks(
    chunks: List[TextChunk], chunk_size: int
) -> List[TextChunk]:
    """
    Merge adjacent chunks that are under _MIN_CHUNK_CHARS into their
    neighbour, as long as the combined size stays within chunk_size.
    """
    if len(chunks) <= 1:
        return chunks

    merged: List[TextChunk] = [chunks[0]]

    for chunk in chunks[1:]:
        prev = merged[-1]
        combined_len = len(prev.content) + len(chunk.content) + 2

        can_merge = (
            len(prev.content) < _MIN_CHUNK_CHARS
            or len(chunk.content) < _MIN_CHUNK_CHARS
        )

        if can_merge and combined_len <= chunk_size:
            merged[-1] = TextChunk(
                content=prev.content + "\n\n" + chunk.content,
                chunk_index=prev.chunk_index,
                metadata={**prev.metadata, "merged": True},
            )
        else:
            merged.append(chunk)

    for i, chunk in enumerate(merged):
        chunk.chunk_index = i

    return merged


# ---------------------------------------------------------------------------
# Preprocessing
# ---------------------------------------------------------------------------


def preprocess_text(text: str) -> str:
    """Regex-based normalization before splitting."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\u201c|\u201d", '"', text)
    text = re.sub(r"\u2018|\u2019|\u0060", "'", text)
    text = re.sub(r"\u2013|\u2014", "-", text)
    return text.strip()


# ---------------------------------------------------------------------------
# Splitting backends
# ---------------------------------------------------------------------------


def _sentence_preserve_prepass(text: str) -> str:
    """spaCy pre-pass: one sentence per line to avoid mid-sentence splits."""
    if not SPACY_MODEL_AVAILABLE or _nlp is None:
        return text
    try:
        doc = _nlp(text)
        sents = [s.text.strip() for s in doc.sents if s.text.strip()]
        return "\n".join(sents) if sents else text
    except Exception as exc:
        logger.warning("spaCy sentence pre-pass failed: %s", exc)
        return text


def _chunk_with_recursive_splitter(
    text: str, chunk_size: int, chunk_overlap: int
) -> List[str]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        length_function=len,
        separators=["\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " ", ""],
        keep_separator=True,
    )
    return [c.strip() for c in splitter.split_text(text) if c and c.strip()]


def _chunk_with_fallback(
    text: str, chunk_size: int, chunk_overlap: int
) -> List[str]:
    """Simple deterministic fallback splitter (no external deps)."""
    if len(text) <= chunk_size:
        return [text.strip()]

    chunks: List[str] = []
    start = 0
    text_len = len(text)

    while start < text_len:
        end = min(start + chunk_size, text_len)
        piece = text[start:end]

        if end < text_len:
            tail = piece[max(0, len(piece) - 120) :]
            rel = max(tail.rfind(". "), tail.rfind("? "), tail.rfind("! "))
            if rel != -1:
                end = start + (len(piece) - len(tail) + rel + 1)
                piece = text[start:end]

        chunks.append(piece.strip())
        if end >= text_len:
            break
        start = max(0, end - chunk_overlap)

    return [c for c in chunks if c]


# ---------------------------------------------------------------------------
# Backwards-compat alias used by tests / management commands
# ---------------------------------------------------------------------------

# expose the document type classifier publicly for tests / admin UI
classify_document = _classify_document
