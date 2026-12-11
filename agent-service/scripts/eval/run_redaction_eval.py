"""Measure redaction quality: regex only vs LLM only vs hybrid.

    cd agent-service
    .venv/Scripts/python scripts/eval/run_redaction_eval.py            # all modes
    .venv/Scripts/python scripts/eval/run_redaction_eval.py --modes regex

Uses the labelled synthetic notes in redaction_dataset/ (see
build_redaction_dataset.py) and the scorer in redaction_scoring.py.

  regex   the deterministic detector alone (app/services/pii_detector.py)
  llm     the LLM redaction prompt alone, on the raw note
  hybrid  what the worker runs: detector masks first, LLM, then re-check

This is the one place allowed to call the real model (CLAUDE.md: real calls
only in scripts/eval/). It needs GEMINI_API_KEY in agent-service/.env. Every
model answer is cached in .cache/ by a hash of (model, prompt, text), so a
re-run only pays for notes or prompts that changed. Results, with every leak
and over-redaction listed, go to results/redaction_eval.json.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from app.config import settings  # noqa: E402
from app.schemas.response_schemas import RedactionChunkResult  # noqa: E402
from app.services import pii_detector, redaction  # noqa: E402
from redaction_scoring import Score, score_note, summary  # noqa: E402

DATASET = HERE / "redaction_dataset"
CACHE = HERE / ".cache" / "redaction"
RESULTS = HERE / "results" / "redaction_eval.json"
MODES = ("regex", "llm", "hybrid")


def load_dataset() -> list[tuple[str, str, dict]]:
    notes = []
    for text_file in sorted(DATASET.glob("note_*.txt")):
        labels = json.loads(text_file.with_suffix(".json").read_text(encoding="utf-8"))
        # Labels are offsets into LF text; a CRLF checkout must not shift them.
        text = text_file.read_text(encoding="utf-8").replace("\r\n", "\n")
        notes.append((text_file.stem, text, labels))
    return notes


def cache_key(mode: str, text: str) -> str:
    material = json.dumps([mode, settings.gemini_model, redaction.SYSTEM_PROMPT, text])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class QuotaExhausted(Exception):
    """The provider's daily request quota is used up: retrying today won't help."""


def _is_daily_quota(exc: Exception) -> bool:
    text = str(exc)
    return getattr(exc, "code", None) == 429 and ("per day" in text or "PerDay" in text)


async def with_retries(call, attempts: int = 4):
    for attempt in range(attempts):
        try:
            return await call()
        except Exception as exc:  # noqa: BLE001 - rate limits and transient 5xx
            if _is_daily_quota(exc):
                raise QuotaExhausted(str(exc).split(". {")[0]) from exc
            code = getattr(exc, "code", None)
            if attempt == attempts - 1 or (isinstance(code, int) and 400 <= code < 500 and code != 429):
                raise
            await asyncio.sleep(5 * 2**attempt)
    raise AssertionError("unreachable")


async def run_note(
    mode: str, text: str, limit: asyncio.Semaphore, stats: dict
) -> RedactionChunkResult | None:
    """The redactor's output for one note, or None if the model could not be
    reached (daily quota used up): that note is then left out of the comparison."""
    if mode == "regex":
        return RedactionChunkResult(
            redacted_text=pii_detector.mask(text, pii_detector.detect(text)), residual_risk="none"
        )

    path = CACHE / f"{cache_key(mode, text)}.json"
    if path.exists():
        stats["cached"] += 1
        cached = RedactionChunkResult.model_validate_json(path.read_text(encoding="utf-8"))
        # Answers cached before the line-break fix get it applied here too.
        return cached.model_copy(
            update={"redacted_text": redaction.restore_line_breaks(text, cached.redacted_text)}
        )

    redact = redaction.redact_chunk if mode == "llm" else redaction.redact_chunk_hybrid
    async with limit:
        if stats["quota_exhausted"]:
            stats["skipped"] += 1
            return None
        try:
            result = await with_retries(lambda: redact(text, 1, 1))
        except QuotaExhausted as exc:
            if not stats["quota_exhausted"]:
                print(f"  {mode}: daily quota used up, no more calls this run ({exc})")
            stats["quota_exhausted"] = True
            stats["skipped"] += 1
            return None
    stats["calls"] += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json(), encoding="utf-8")
    return result


async def collect(mode: str, notes, concurrency: int) -> tuple[list, dict]:
    limit = asyncio.Semaphore(concurrency)
    stats = {"calls": 0, "cached": 0, "skipped": 0, "quota_exhausted": False}
    results = await asyncio.gather(*(run_note(mode, text, limit, stats) for _, text, _ in notes))
    return results, stats


def score_mode(notes, results, stats: dict, compared: set[str]) -> dict:
    """Score one mode on the notes every mode has a result for, so the modes
    are compared on exactly the same notes."""
    total = Score()
    flagged_for_review = 0
    for (note_id, text, labels), result in zip(notes, results, strict=True):
        if note_id not in compared:
            continue
        total.add(score_note(text, result.redacted_text, labels, note_id))
        if redaction.summarise([result])["redaction_status"] == "needs_manual_review":
            flagged_for_review += 1

    report = summary(total)
    report["documents"] = len(compared)
    report["sent_to_manual_review"] = flagged_for_review
    report["model_calls"] = {
        "made": stats["calls"], "from_cache": stats["cached"], "not_run": stats["skipped"],
    }
    report["leaks"] = total.leaks
    report["over_redacted"] = total.over_redacted
    return report


def pct(value: float | None) -> str:
    return "–" if value is None else f"{100 * value:.1f}%"


def print_tables(reports: dict[str, dict]) -> None:
    modes = list(reports)
    print("\nOverall")
    print("| metric | " + " | ".join(modes) + " |")
    print("|---|" + "---|" * len(modes))
    rows = [
        ("recall (strict category)", "recall_strict"),
        ("recall (any placeholder) = 1 − leak rate", "recall_any_placeholder"),
        ("precision (redactions that hit PII)", "precision_regions_on_pii"),
        ("F1", "f1"),
        ("over-redaction of negatives", "over_redaction_rate"),
    ]
    for label, key in rows:
        print(f"| {label} | " + " | ".join(pct(reports[m]["overall"][key]) for m in modes) + " |")
    print("| leaked spans | " + " | ".join(str(reports[m]["overall"]["leaked_spans"]) for m in modes) + " |")
    print("| documents sent to manual review | "
          + " | ".join(f"{reports[m]['sent_to_manual_review']}/{reports[m]['documents']}" for m in modes) + " |")

    print("\nPer category: precision / recall / F1")
    categories = sorted(next(iter(reports.values()))["per_category"])
    print("| category | gold | " + " | ".join(modes) + " |")
    print("|---|---|" + "---|" * len(modes))
    for category in categories:
        cells = []
        for m in modes:
            c = reports[m]["per_category"][category]
            cells.append(f"{pct(c['precision'])} / {pct(c['recall'])} / {pct(c['f1'])}")
        gold = reports[modes[0]]["per_category"][category]["gold"]
        print(f"| {category} | {gold} | " + " | ".join(cells) + " |")


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--modes", default=",".join(MODES))
    parser.add_argument("--concurrency", type=int, default=3)
    args = parser.parse_args()
    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    unknown = set(modes) - set(MODES)
    if unknown:
        parser.error(f"unknown mode(s): {', '.join(sorted(unknown))}")

    notes = load_dataset()
    print(f"{len(notes)} notes; modes: {', '.join(modes)}")
    if any(m != "regex" for m in modes):
        if settings.ai_provider != "gemini" or not settings.gemini_api_key:
            print("The llm and hybrid modes need AI_PROVIDER=gemini and GEMINI_API_KEY.")
            return 1
        print(f"Model: {settings.gemini_model} (cache: {CACHE})")

    collected = {}
    for mode in modes:
        collected[mode] = await collect(mode, notes, args.concurrency)
        stats = collected[mode][1]
        print(f"  {mode}: {stats['calls']} model call(s), {stats['cached']} from cache, "
              f"{stats['skipped']} not run")

    compared = {
        note_id
        for index, (note_id, _, _) in enumerate(notes)
        if all(collected[mode][0][index] is not None for mode in modes)
    }
    complete = len(compared) == len(notes)
    print(f"\nCompared on {len(compared)} of {len(notes)} notes"
          + ("" if complete else " (PARTIAL: re-run when quota allows; cached answers are reused)"))

    reports = {
        mode: score_mode(notes, results, stats, compared)
        for mode, (results, stats) in collected.items()
    }
    print_tables(reports)
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "model": settings.gemini_model,
        "notes": len(notes),
        "notes_compared": sorted(compared),
        "complete": complete,
        "modes": reports,
    }
    RESULTS.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"\nWrote {RESULTS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
