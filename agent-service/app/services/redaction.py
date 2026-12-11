"""PII scan and redaction over raw session material.

Runs before a human ever reads the document, so an organisation can share real
session notes without a manual redaction burden blocking every submission.

Hybrid: a deterministic layer (app/services/pii_detector.py) runs first and
masks every identifier with a fixed shape (phones, Aadhaar, PAN, emails,
case numbers, dates of birth) before the model sees the text. The model then
handles what patterns can't: names, places, indirect identifiers. Afterwards
the same detector re-scans the model's output; anything it finds there is
masked too and forces the document to manual review, because it means the
model rewrote or reintroduced an identifier.

Two deliberate conservatisms:

  * A document that needed more than `redaction_max_auto_chunks` passes to
    `needs_manual_review` rather than `cleared`. More chunks means more
    independent chances the model missed an identifier, and nobody should
    build a published insight off material that was never checked by a person.
  * Any chunk reporting residual risk above "low" downgrades the whole
    document the same way. One uncertain paragraph is enough.
"""

from __future__ import annotations

from collections import defaultdict

from app.clients.ai_client import generate_structured
from app.config import settings
from app.schemas.response_schemas import RedactionChunkResult, RedactionFinding
from app.services import pii_detector

SYSTEM_PROMPT = """\
You are a redaction pass over raw material from a legal-aid organisation's \
session notes, transcripts, or slides. This material concerns vulnerable \
people seeking legal help, so the cost of leaving an identifier in is high.

Replace every direct and indirect identifier with a typed placeholder:

  [REDACTED: PERSON]        names, initials, nicknames, relationship handles \
                            that identify one person ("Ramesh's wife")
  [REDACTED: LOCATION]      villages, neighbourhoods, streets, landmarks, and \
                            any address more specific than a district
  [REDACTED: PHONE]         phone and fax numbers
  [REDACTED: EMAIL]         email addresses
  [REDACTED: ID_NUMBER]     Aadhaar, PAN, voter ID, ration card, any national \
                            or state identifier
  [REDACTED: CASE_NUMBER]   case, FIR, petition, and docket numbers
  [REDACTED: DATE_OF_BIRTH] dates of birth and exact ages of individuals
  [REDACTED: FINANCIAL]     bank accounts, individual payment amounts tied to \
                            a named person
  [REDACTED: ORGANISATION]  small private employers or named private parties \
                            that would identify an individual
  [REDACTED: OTHER]         anything else that could single someone out

Preserve, do NOT redact:

  * Public institutions and their offices — KSLSA, DLSA, NALSA, Lok Adalat, \
    district and taluk legal services authorities, courts, police departments \
    as institutions. These are the subject matter, not personal data.
  * Job titles and roles held generically — "the district judge", "a PLV", \
    "the panel advocate", "a member secretary".
  * District and state names. Geography at district level is analytically \
    essential and is not itself identifying.
  * Every substantive fact: what happened, what worked, what failed, numbers, \
    dates of events, and all reasoning. Redaction must not remove meaning.

Output rules:

  * Some identifiers are already replaced with placeholders such as \
    [REDACTED: PHONE] before you see the text. Keep them exactly as they are \
    and do not count them in your findings.
  * Return the full chunk with substitutions applied. Do not summarise, \
    shorten, reorder, or comment on it. Length should be close to the input.
  * Report findings as counts by category. Never repeat a redacted value in \
    the findings — that would defeat the purpose.
  * Set `residual_risk` honestly. Use "medium" or "high" if the text contains \
    indirect identifiers you could not fully neutralise without destroying \
    meaning (for example, a description so specific that only one person in a \
    district could match it), and explain in `residual_note` without quoting \
    the value.
"""


def chunk_text(text: str, chunk_chars: int) -> list[str]:
    """Split on paragraph boundaries so a redaction never straddles a sentence."""
    if len(text) <= chunk_chars:
        return [text]

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for paragraph in text.split("\n\n"):
        block = paragraph + "\n\n"

        # A single paragraph longer than the window gets hard-split on lines.
        if len(block) > chunk_chars:
            if current:
                chunks.append("".join(current).strip())
                current, current_len = [], 0
            for i in range(0, len(block), chunk_chars):
                chunks.append(block[i : i + chunk_chars].strip())
            continue

        if current_len + len(block) > chunk_chars and current:
            chunks.append("".join(current).strip())
            current, current_len = [], 0

        current.append(block)
        current_len += len(block)

    if current:
        chunks.append("".join(current).strip())

    return [c for c in chunks if c]


def restore_line_breaks(source: str, output: str) -> str:
    """Undo escaped line breaks the model sometimes writes into its JSON.

    The redaction eval found the model returning a literal backslash-n
    instead of a line break in 30 of 33 answers, which would store "\\n"
    text in place of paragraphs. Only applied when the source itself has no
    literal backslash-n, so genuine ones are left alone.
    """
    if "\\n" in source or "\\n" not in output:
        return output
    return output.replace("\\r\\n", "\n").replace("\\n", "\n")


async def redact_chunk(chunk: str, index: int, total: int) -> RedactionChunkResult:
    """One LLM call: redact chunk `index` (1-based) of `total`."""
    result = await generate_structured(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=(
            f"Chunk {index} of {total}. Redact it and return the full text.\n\n"
            f"<<<\n{chunk}\n>>>"
        ),
        output_model=RedactionChunkResult,
        max_output_tokens=32000,
    )
    return result.model_copy(
        update={"redacted_text": restore_line_breaks(chunk, result.redacted_text)}
    )


RISK_ORDER = {"none": 0, "low": 1, "medium": 2, "high": 3}


async def redact_chunk_hybrid(chunk: str, index: int, total: int) -> RedactionChunkResult:
    """Deterministic masking, then the LLM, then a deterministic re-check.

    The returned findings include what the deterministic layer masked. If the
    re-check finds an identifier in the model's output, it is masked there as
    well and the chunk is marked high risk, which sends the whole document to
    manual review (see summarise).
    """
    detected = pii_detector.detect(chunk)
    result = await redact_chunk(pii_detector.mask(chunk, detected), index, total)

    totals: dict[str, int] = defaultdict(int)
    notes: dict[str, str | None] = {}
    for finding in result.findings:
        totals[finding.category] += finding.count
        notes.setdefault(finding.category, finding.note)
    for category, count in pii_detector.counts(detected).items():
        totals[category] += count
        notes.setdefault(category, "Matched a known identifier format.")

    redacted_text = result.redacted_text
    residual_risk = result.residual_risk
    residual_note = result.residual_note
    leaked = pii_detector.detect(redacted_text)
    if leaked:
        redacted_text = pii_detector.mask(redacted_text, leaked)
        residual_risk = "high"
        kinds = ", ".join(sorted({d.kind for d in leaked}))
        residual_note = (
            f"The post-check found {len(leaked)} identifier(s) ({kinds}) in the model's "
            "output; they were masked, and a person should check the rest."
        )

    return result.model_copy(
        update={
            "redacted_text": redacted_text,
            "residual_risk": residual_risk,
            "residual_note": residual_note,
            "findings": [
                RedactionFinding(category=category, count=count, note=notes[category])
                for category, count in totals.items()
            ],
        }
    )


def summarise(results: list[RedactionChunkResult]) -> dict:
    """Combine per-chunk results (in chunk order) into one verdict.

    Pure: no I/O, so the decision rules are easy to test. The pipeline's redact
    stage (app/worker/pipeline.py) produces `results`, one per chunk.
    """
    chunk_count = len(results)
    redacted_text = "\n\n".join(r.redacted_text.strip() for r in results)

    totals: dict[str, int] = defaultdict(int)
    notes: dict[str, str] = {}
    for result in results:
        for finding in result.findings:
            totals[finding.category] += finding.count
            if finding.note and finding.category not in notes:
                notes[finding.category] = finding.note

    findings = [
        RedactionFinding(category=category, count=count, note=notes.get(category))
        for category, count in sorted(totals.items(), key=lambda kv: -kv[1])
    ]

    worst_risk = max(
        (r.residual_risk for r in results), key=lambda r: RISK_ORDER[r], default="none"
    )
    residual_notes = [r.residual_note for r in results if r.residual_note]

    status_value = "cleared"
    reason: str | None = None

    if chunk_count > settings.redaction_max_auto_chunks:
        status_value = "needs_manual_review"
        reason = (
            f"Document was split into {chunk_count} chunks "
            f"(auto-clear limit is {settings.redaction_max_auto_chunks}). "
            "Longer documents get a human check before anything is built from them."
        )
    elif RISK_ORDER[worst_risk] >= RISK_ORDER["medium"]:
        status_value = "needs_manual_review"
        reason = "The model flagged indirect identifiers it could not fully neutralise. " + (
            residual_notes[0] if residual_notes else ""
        )

    return {
        "redacted_text": redacted_text,
        "findings": findings,
        "residual_risk": worst_risk,
        "chunk_count": chunk_count,
        "redaction_status": status_value,
        "reason": reason,
    }
