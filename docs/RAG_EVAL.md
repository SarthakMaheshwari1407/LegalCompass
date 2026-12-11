# "Ask the library" evaluation

> **Status: partial.** Retrieval is measured with the real embedding model.
> Answer quality (citation accuracy with the real model, how often it
> declines, how many unsupported claims the real verifier catches) is **not
> measured yet**: the Gemini key is on the free tier and its daily
> generation quota was used up (see REDACTION_EVAL.md). Every number below
> is a real measurement; nothing is estimated.

## What is evaluated

`agent-service/scripts/eval/run_rag_eval.py` loads a synthetic library into
the local database for a throwaway org and asks every question as a
signed-in **reader**. It deletes everything afterwards.

**Library** (`rag_dataset/library.json`): 20 synthetic insights on distinct
legal-aid topics. Examples:
- PLV camps, widow pensions, Lok Adalat motor claims, cyber fraud;
- brick-kiln wages, disability certificates, prison legal aid, child marriage;
- transgender ID, acid-attack compensation, bonded labour, POCSO, MGNREGA.

One insight (`p19`) is visible to **verified organisations only**, so a
reader must never get it.

**Questions** (`rag_dataset/questions.json`, 52):

| kind | n | correct behaviour |
|---|---|---|
| single | 40 | answer from the one expected insight (two questions per topic) |
| multi | 4 | answer from both expected insights |
| none | 3 | nothing in the library answers it (patents, GST, cricket): say so |
| hidden | 2 | only the members-only insight answers it: the reader must get nothing from it |
| helpline | 3 | someone describing their own emergency: the helpline reply, not the library |

**Metrics**
- **Recall@5:** expected insights among the top 5 retrieved.
- **Citation accuracy:** surviving citations that point at an expected insight.
- **Unsupported claims caught:** for every drafted answer, the eval *plants*
  a false claim ("funded by the World Bank and reached 50,000 families")
  citing a real excerpt; this is the share the verification removes.
- **Also counted:** visibility violations, helpline correctness, and how
  often the emergency rule fires on ordinary questions.

## Results

### Retrieval, real embeddings (`--llm real --retrieval-only`)

Embeddings: `gemini-embedding-001`. Search: vector + Postgres full-text,
fused with RRF. Run 2026-12-11.

| metric | result |
|---|---|
| recall@5 (single + multi, 44 questions) | **1.00** |
| hit@5 (at least one expected insight in the top 5) | 1.00 |
| visibility violations (members-only insight retrieved for a reader) | **0** |
| emergencies caught by the rule (out of 3) | 2 |
| ordinary questions wrongly treated as emergencies (49) | 0 |

### Plumbing, scripted model (`--llm fake`; the same run is in CI)

Real Postgres full-text retrieval and the real verification code. The
"model" is scripted:
- the draft quotes the first two excerpts verbatim;
- the verifier accepts a claim only if its text is in the cited source.

This checks the wiring, not model quality.

| metric | result |
|---|---|
| recall@5, lexical only | 1.00 |
| citation accuracy | 0.955 |
| planted unsupported claims caught | 1.00 (52 of 52 drafts) |
| genuine claims wrongly removed | 0 of 96 |
| visibility violations | 0 |
| unanswerable questions answered "no answer" | 0.20 (the scripted model always answers: not meaningful here) |
| helpline correct | 0.67 (rule caught 2/3; the third needs the model's own flag, which the script never sets) |

### Answer quality, real model (`--llm real`)

**Not measured yet.** This needs about 110 generation calls (a draft and a
verification per question).

## What the results show

1. **Visibility holds.** The members-only insight never came back for a
   reader, even for the two questions written to find it. Retrieval checks
   every candidate with the same rules as row-level security, and a CI
   test fails if that check is removed (verified by switching it off).
2. **Retrieval works on this library**, but the library is easy: 20 insights
   on clearly different topics. Recall@5 of 1.00 says the pipeline is
   wired correctly, not that it would hold at 2,000 overlapping insights.
3. **Retrieval always returns 5 posts, even for unrelated questions.** For
   "rules for cricket umpires" the top 5 were land mediation, wages,
   disability certificates… Vector search has no similarity cut-off, so
   declining depends entirely on the model and the verifier. That is the
   most important thing the real-model run needs to measure. A
   minimum-similarity threshold would add a cheaper first line of defence.
4. **The emergency rule is deliberately narrow.** It needs both first-person
   wording and an urgent term. It caught 2 of the 3 emergencies and fired on
   none of the 49 ordinary questions. The miss ("…is threatening me, help
   me"; the rule only knows "threaten") is meant to be caught by the
   model's `personal_legal_problem` flag; whether it is will show in the
   real run.

## Reproduce

```powershell
cd agent-service
.\.venv\Scripts\python scripts\eval\run_rag_eval.py --llm fake                     # free; also in CI (tests/test_rag_eval.py)
.\.venv\Scripts\python scripts\eval\run_rag_eval.py --llm real --retrieval-only    # embeddings only
.\.venv\Scripts\python scripts\eval\run_rag_eval.py --llm real                     # full: needs Gemini quota
```
Per-question results: `agent-service/scripts/eval/results/rag_eval_*.json`.
