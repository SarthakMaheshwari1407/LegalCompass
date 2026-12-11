# Privacy controls

How LegalCompass protects raw session material once it is uploaded: who can
see what, what is recorded, and when it is deleted. Code references are to
this repository; the SQL lives in `supabase/migrations/20261211050100_privacy_hardening.sql`.

## 1. Audit log (tamper-evident)

Table `audit_events`. Admins can read it; nobody, the database superuser
included, can update, delete or truncate it through SQL: triggers refuse.

**What is logged**

| action | when | actor |
|---|---|---|
| `submission.viewed` | an admin opens a submission's redacted text (admin queue, or someone else's submission page) | the admin |
| `redaction.approved` / `redaction.rejected` | an admin decides a submission waiting for review (rejections record the reason) | the admin |
| `post.approved` / `post.rejected` / `post.changes_requested` | post moderation | the admin |
| `organization.verified` / `organization.unverified` | an org's verified flag changes | the admin |
| `job.requeued` | a dead ingestion job is requeued | the admin |
| `submission.retention_purged` | the retention sweep removes raw material | system (worker) |

Events are written by database triggers and functions, not by the web app,
so every route that makes the change, and any script or SQL session, is
logged the same way. The actor is taken from the session (`auth.uid()`), so
a caller can't log something in someone else's name. An admin view is
recorded *before* the text is returned; if that write fails, nothing is
shown.

**How tampering is detected**

Each row stores `prev_hash` (the previous row's hash) and `hash =
sha256(canonical text of the row, including prev_hash)`. Rows are appended
under a lock, so ids follow chain order.

```powershell
cd agent-service
.\.venv\Scripts\python scripts\verify_audit_chain.py
```

This recomputes every hash in Python. Exit code 0 means intact; 1 means
tampering was found, and each broken row is named:
- an edited row no longer matches its hash;
- a deleted row leaves the next row pointing at a hash that isn't there.

**Limit, and how production closes it.** Someone with full database control
could rewrite the *entire* chain consistently. The script prints the latest
hash so it can be kept outside the database; in production, publish it
regularly to an append-only store (a log service, or object storage with a
retention lock). A later chain that doesn't contain that hash has been
rewritten.

## 2. Encryption of extracted text (envelope encryption)

`raw_submissions.extracted_text` is the full unredacted text of an upload.
The worker encrypts it before writing (`agent-service/app/services/envelope.py`):

1. A random 256-bit **data key** per value encrypts the text (AES-256-GCM).
2. The **master key** encrypts ("wraps") the data key.
3. The database stores `enc:v1:<key id>:<wrapped data key>:<ciphertext>`.

Both layers bind the submission id as associated data, so a value copied
onto another row won't decrypt, and GCM makes any edit fail loudly. A
`CHECK` constraint refuses any non-encrypted value.

**Who can decrypt:** only the worker. The master key
(`EXTRACTED_TEXT_MASTER_KEY`) exists only in `agent-service/.env`. The web
app never reads `extracted_text` (the `raw_submissions_review` view
excludes it), and database access or a leaked backup yields ciphertext only.

**Mapping to a cloud KMS in production**

| here (local) | production |
|---|---|
| master key in `EXTRACTED_TEXT_MASTER_KEY` | a KMS key (AWS KMS, Google Cloud KMS, Azure Key Vault) that never leaves the KMS |
| wrap the data key with AES-GCM | `GenerateDataKey`, or `Encrypt` of the data key, with the submission id as encryption context / AAD |
| unwrap with AES-GCM | `Decrypt` of the wrapped key; only the worker's service identity has decrypt permission |
| key id `local-1` | the KMS key ARN / resource name or key version |
| anyone with the `.env` file | IAM policy decides who can decrypt, and every decrypt is logged by the KMS |

**Rotation:** generate a new master key with a new key id. Re-wrap each data
key (decrypt the small wrapped key with the old master key, encrypt it with
the new one); the documents themselves are never re-encrypted. This is the
main reason for the envelope design. Until a rotation job exists, the
worker only reads values wrapped with its current key id and refuses others
with a clear error.

Generate a local key:

```powershell
cd agent-service
.\.venv\Scripts\python -c "from app.services.envelope import generate_master_key; print(generate_master_key())"
```

Losing the master key makes existing extracted text unreadable. That is
acceptable here, because it is only needed until redaction finishes (and is
deleted by retention anyway); in production, the KMS's key backup and
deletion window prevent it.

## 3. Retention

A `retention_sweep` job on the ingestion queue runs every
`RETENTION_SWEEP_INTERVAL_SECONDS` (default 3600). For every submission
cleared more than `RETENTION_DAYS` ago (default 30), it:
- deletes the raw upload from storage;
- sets `extracted_text` to null and `purged_at` to now;
- writes a `submission.retention_purged` audit event.

The redacted text and the redaction report stay: they are what
organisations and admins work with.

Each sweep queues the next one, and every worker queues one at startup if
none is waiting, so the schedule needs no external cron. Files are deleted
before the database is updated: if a sweep fails halfway, the next one
deletes the same paths again, which is harmless.

## Known gaps

- Submissions that are **rejected or failed** are not purged yet; only
  cleared ones are. They should get the same retention.
- The worker connects to Postgres as `postgres`. In production it should use
  a dedicated role with exactly the grants it needs (including execute on
  `audit_append`, which client roles are denied).
- Rows written before encryption was added (if any) stay plaintext; the
  constraint is `NOT VALID` for them, and the worker still reads them.
- Admin *reads* of the audit log itself are not logged.
