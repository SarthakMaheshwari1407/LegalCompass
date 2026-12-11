# Redaction evaluation

> **Status: partial.** The hybrid mode (what the worker actually runs) is
> **not measured yet**, and the LLM-only mode covers 33 of the 50 notes. The
> Gemini key in use is on the free tier (20 generate requests per day per
> model). The full run needs about 67 more calls. Every answer is cached, so
> re-running the script later only pays for the missing ones. All numbers
> below are real measurements; nothing is estimated.

## What is measured

`agent-service/scripts/eval/run_redaction_eval.py` runs three redactors over
a labelled set of synthetic session notes and scores each one:

| mode | what it is |
|---|---|
| **regex** | the deterministic detector alone (`app/services/pii_detector.py`): patterns + Aadhaar Verhoeff checksum + PAN holder-type check |
| **llm** | the LLM redaction prompt alone, on the raw note |
| **hybrid** | what the worker runs: the detector masks first, then the LLM, then the detector re-checks the output (any hit is masked and forces manual review) |

**Dataset** (`scripts/eval/redaction_dataset/`, built by
`build_redaction_dataset.py`, seed 13): 50 synthetic notes in Indian
legal-aid style, with exact span labels.
- 439 PII spans in 8 categories (PERSON 130, LOCATION 74, DATE_OF_BIRTH 54,
  PHONE 51, ID_NUMBER 49, CASE_NUMBER 43, EMAIL 29, ORGANISATION 9).
- 367 "must not redact" spans: KSLSA/DLSA and other institutions, districts,
  roles, event dates, statute numbers, amounts, the 15100 helpline.
- Every 10th note contains no PII at all.
- No real people: names are random first name + surname combinations, and
  emails use the reserved `example.com` / `example.in` domains.

**Scoring** (`redaction_scoring.py`, unit-tested in
`tests/test_redaction_scoring.py`): the original and redacted text are
aligned word by word, and each stretch replaced by a placeholder becomes a
predicted region.
- *Recall (strict)*: the region carries the gold category.
- *Recall (any)*: any placeholder covers the span; 1 − this = the leak rate.
- *Precision*: share of redacted regions that cover real PII.
- *Over-redaction*: share of must-keep spans that got redacted.

Model: `gemini-3.6-flash` (fallback `gemini-3.7-flash`), run 2026-12-11.

## Results

### regex: all 50 notes

| metric | regex |
|---|---|
| recall (strict) | 48.5% |
| leaked spans | 226 of 439 |
| precision | 100.0% |
| over-redaction of negatives | 0.0% |

| category | gold | precision / recall |
|---|---|---|
| DATE_OF_BIRTH | 54 | 100% / 100% |
| EMAIL | 29 | 100% / 100% |
| ID_NUMBER | 49 | 100% / 100% |
| PHONE | 51 | 100% / 86.3% |
| CASE_NUMBER | 43 | 100% / 86.0% |
| PERSON, LOCATION, ORGANISATION | 213 | not attempted (no fixed format) |

### regex vs llm: the same 33 notes (the notes the LLM run reached)

| metric | regex | llm |
|---|---|---|
| recall (strict category) | 47.5% | **100.0%** |
| leaked spans | 157 | **0** |
| precision (redactions that hit PII) | 100.0% | 97.8% |
| F1 | 64.4% | 98.9% |
| over-redaction of negatives | 0.0% | 2.0% |

| category | gold | regex P / R | llm P / R |
|---|---|---|---|
| PERSON | 89 | – / 0% | 92.7% / 100% |
| LOCATION | 51 | – / 0% | 100% / 100% |
| DATE_OF_BIRTH | 37 | 100% / 100% | 100% / 100% |
| PHONE | 35 | 100% / 85.7% | 100% / 100% |
| CASE_NUMBER | 31 | 100% / 83.9% | 100% / 100% |
| ID_NUMBER | 31 | 100% / 100% | 100% / 100% |
| EMAIL | 18 | 100% / 100% | 100% / 100% |
| ORGANISATION | 7 | – / 0% | 100% / 100% |

### hybrid

**Not measured yet** (quota). Run `python scripts/eval/run_redaction_eval.py`
again once quota is available and replace this section with its output.

## What the failures show

1. **The regex misses formats it was never written for.**
   - Phones written 3-3-4 (`778 965 6515`) and FIRs written "Crime No.
     104/2023" are not caught: these two formats account for every regex
     miss in the categories it handles.
   - Both were planted on purpose. I deliberately did *not* add patterns for
     them after seeing the results: tuning the detector to a dataset written
     by the same person only makes the numbers flattering.
   - The real lesson: patterns are precise but brittle, so the model pass is
     still needed even for "structured" identifiers.

2. **The LLM's only precision losses are policy disagreements with my
   labels, not mistakes.**
   - All 7 extra PERSON redactions are relationship handles ("her husband",
     "the survivor's sister"). The redaction prompt explicitly asks for
     those, because in a small village they identify one person; the
     dataset doesn't label them.
   - The 2.0% over-redaction is five compensation amounts (`Rs. 8,000` …),
     which the prompt's "payment amounts tied to a person" rule covers. I
     labelled them as must-keep.
   - Both are labelling decisions to settle with the programme team, not
     model errors.

3. **The eval found two real bugs before any user did.**
   - **Verhoeff inverse table wrong:** about 40% of valid Aadhaar-format
     numbers went undetected. The single unit test happened to pass. Fixed,
     with the textbook vector and a 10,000-number round-trip test.
   - **Literal `\n` in model output:** 30 of 33 answers wrote a
     backslash-n as text instead of a line break, so every stored redaction
     would have shown "\n" in place of paragraphs. Fixed in `redact_chunk`
     (with a test), and the scorer applies the same fix to cached answers.

4. **Why hybrid still matters when the LLM scored 100% here.**
   - These notes are templated and clean, so they are an easy test for a
     strong model.
   - The hybrid design's value is the cases this set barely covers: the
     model never sees identifiers with a fixed shape, so it can't leak them;
     and a deterministic re-check catches any it rewrites or restores. That
     makes the safety net independent of model behaviour on a bad day.
   - Measuring it is the open item above.

## Limits of this evaluation

- Synthetic, templated English text from one author. It says nothing yet
  about real notes, OCR noise, Kannada or Hindi script, spelled-out numbers
  ("nine eight four five…"), or indirect identifiers ("the only woman
  sarpanch in the taluk").
- Small: 33 notes for the model comparison. Differences of a few points are
  within noise.
- The regex and the dataset were written by the same person. Treat regex
  recall on the formats it knows as an upper bound.

## Reproduce

```powershell
cd agent-service
.\.venv\Scripts\python scripts\eval\build_redaction_dataset.py      # same files (seeded)
.\.venv\Scripts\python scripts\eval\run_redaction_eval.py --modes regex      # free, no API
.\.venv\Scripts\python scripts\eval\run_redaction_eval.py           # needs GEMINI_API_KEY
```
Raw results, with every leak and over-redaction listed per note:
`agent-service/scripts/eval/results/redaction_eval.json`.
