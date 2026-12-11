"""Score a redaction against labelled spans.

A redactor returns text, not spans: "Ramesh called" becomes "[REDACTED:
PERSON] called". To compare that with the labels, the original and redacted
text are aligned word by word (difflib), and every stretch of original
words replaced by one or more placeholders becomes a predicted region
carrying those placeholders' categories. Then:

  recall (strict)   a gold span counts as found if a region overlapping it
                    carries the gold category;
  recall (any)      … if any region overlaps it at all. 1 - this is the leak
                    rate: identifiers that survived in the output;
  precision         a region is correct for category C if it carries C and
                    overlaps a gold span of category C;
  over-redaction    share of "must not redact" spans that a region overlaps.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher

PLACEHOLDER = re.compile(r"\[REDACTED: ([A-Z_]+)\]")
# Placeholders are one token; other tokens stop at whitespace or "[" so that
# "([REDACTED: PHONE]," splits into "(", the placeholder, ",".
TOKEN = re.compile(r"\[REDACTED: [A-Z_]+\]|[^\s\[]+|\[")

REMOVED = "(removed)"  # original words deleted without any placeholder


@dataclass(frozen=True)
class Region:
    start: int
    end: int
    categories: frozenset[str]


def _overlaps(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def redacted_regions(original: str, redacted: str) -> list[Region]:
    """Which parts of `original` the redactor replaced, and with what."""
    source = [(m.group(), m.start(), m.end()) for m in TOKEN.finditer(original)]
    target = [m.group() for m in TOKEN.finditer(redacted)]
    matcher = SequenceMatcher(None, [t for t, _, _ in source], target, autojunk=False)

    regions: list[Region] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or i1 == i2:
            continue  # unchanged, or something inserted that replaced nothing
        categories = frozenset(
            m.group(1) for token in target[j1:j2] if (m := PLACEHOLDER.fullmatch(token))
        )
        if tag == "replace" and not categories:
            continue  # reworded, not redacted (e.g. punctuation or case changes)
        regions.append(Region(source[i1][1], source[i2 - 1][2], categories or frozenset({REMOVED})))
    return regions


@dataclass
class Score:
    gold: Counter = field(default_factory=Counter)
    found_strict: Counter = field(default_factory=Counter)
    found_any: Counter = field(default_factory=Counter)
    predicted: Counter = field(default_factory=Counter)
    predicted_correct: Counter = field(default_factory=Counter)
    regions: int = 0
    regions_on_pii: int = 0
    negatives: int = 0
    negatives_hit: int = 0
    leaks: list[dict] = field(default_factory=list)
    over_redacted: list[dict] = field(default_factory=list)

    def add(self, other: Score) -> None:
        for name in ("gold", "found_strict", "found_any", "predicted", "predicted_correct"):
            getattr(self, name).update(getattr(other, name))
        self.regions += other.regions
        self.regions_on_pii += other.regions_on_pii
        self.negatives += other.negatives
        self.negatives_hit += other.negatives_hit
        self.leaks += other.leaks
        self.over_redacted += other.over_redacted


def score_note(original: str, redacted: str, labels: dict, note_id: str = "") -> Score:
    regions = redacted_regions(original, redacted)
    score = Score(regions=len(regions))

    for span in labels["spans"]:
        category = span["category"]
        score.gold[category] += 1
        hits = [r for r in regions if _overlaps(r.start, r.end, span["start"], span["end"])]
        if hits:
            score.found_any[category] += 1
        else:
            score.leaks.append({"note": note_id, **span})
        if any(category in r.categories for r in hits):
            score.found_strict[category] += 1

    for region in regions:
        overlapping = [
            s for s in labels["spans"] if _overlaps(region.start, region.end, s["start"], s["end"])
        ]
        if overlapping:
            score.regions_on_pii += 1
        for category in region.categories:
            score.predicted[category] += 1
            if any(s["category"] == category for s in overlapping):
                score.predicted_correct[category] += 1

    for negative in labels["negatives"]:
        score.negatives += 1
        if any(_overlaps(r.start, r.end, negative["start"], negative["end"]) for r in regions):
            score.negatives_hit += 1
            score.over_redacted.append({"note": note_id, **negative})
    return score


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def f1(precision: float | None, recall: float | None) -> float | None:
    if not precision or not recall:
        return 0.0 if precision is not None and recall is not None else None
    return 2 * precision * recall / (precision + recall)


def summary(score: Score) -> dict:
    """Per-category and overall metrics as plain numbers (for JSON and tables)."""
    categories = sorted(score.gold)
    per_category = {}
    for category in categories:
        recall = ratio(score.found_strict[category], score.gold[category])
        precision = ratio(score.predicted_correct[category], score.predicted[category])
        per_category[category] = {
            "gold": score.gold[category],
            "precision": precision,
            "recall": recall,
            "f1": f1(precision, recall),
            "recall_any_placeholder": ratio(score.found_any[category], score.gold[category]),
        }
    total_gold = sum(score.gold.values())
    overall_recall = ratio(sum(score.found_strict.values()), total_gold)
    overall_precision = ratio(score.regions_on_pii, score.regions)
    return {
        "per_category": per_category,
        "overall": {
            "gold_spans": total_gold,
            "recall_strict": overall_recall,
            "recall_any_placeholder": ratio(sum(score.found_any.values()), total_gold),
            "precision_regions_on_pii": overall_precision,
            "f1": f1(overall_precision, overall_recall),
            "leaked_spans": len(score.leaks),
            "negatives": score.negatives,
            "over_redaction_rate": ratio(score.negatives_hit, score.negatives),
        },
    }
