import { randomUUID } from "node:crypto";

import type { SupabaseClient } from "@supabase/supabase-js";
import { describe, expect, it } from "vitest";

import { registerUpload, type UploadInput } from "@/lib/submissions/registerUpload";
import type { Database } from "@/types/database.types";

/** Let other pending promises run, like a real network round trip would. */
const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

type Row = Record<string, unknown> & { id: string; redaction_status: string };

/**
 * Just enough of the Supabase client for registerUpload, backed by arrays.
 * It enforces the same rule as the real unique (org_id, client_request_id)
 * constraint, answering a duplicate INSERT with Postgres error 23505.
 */
class FakeSupabase {
  rows: Row[] = [];
  files = new Map<string, Blob>();
  removed: string[] = [];
  failNextInsert: { code: string; message: string } | null = null;
  failNextUpload: { message: string } | null = null;

  storage = {
    from: () => ({
      upload: async (path: string, body: Blob) => {
        await tick();
        if (this.failNextUpload) {
          const error = this.failNextUpload;
          this.failNextUpload = null;
          return { error };
        }
        this.files.set(path, body);
        return { error: null };
      },
      remove: async (paths: string[]) => {
        await tick();
        for (const path of paths) this.files.delete(path);
        this.removed.push(...paths);
        return { error: null };
      },
    }),
  };

  from(table: string) {
    expect(table).toBe("raw_submissions");
    const filters: Record<string, unknown> = {};
    let inserted: Record<string, unknown> | null = null;

    const query = {
      select: () => query,
      eq: (column: string, value: unknown) => {
        filters[column] = value;
        return query;
      },
      insert: (values: Record<string, unknown>) => {
        inserted = values;
        return query;
      },
      maybeSingle: async () => {
        await tick();
        const row = this.rows.find((r) =>
          Object.entries(filters).every(([column, value]) => r[column] === value),
        );
        return { data: row ? { id: row.id, redaction_status: row.redaction_status } : null, error: null };
      },
      single: async () => {
        await tick();
        const values = inserted!;
        if (this.failNextInsert) {
          const error = this.failNextInsert;
          this.failNextInsert = null;
          return { data: null, error };
        }
        const duplicate = this.rows.some(
          (r) => r.org_id === values.org_id && r.client_request_id === values.client_request_id,
        );
        if (duplicate) {
          return { data: null, error: { code: "23505", message: "duplicate key value" } };
        }
        const row = { ...values, id: randomUUID() } as Row;
        this.rows.push(row);
        return { data: { id: row.id, redaction_status: row.redaction_status }, error: null };
      },
    };
    return query;
  }

  asClient() {
    return this as unknown as SupabaseClient<Database>;
  }
}

const ORG = "11111111-1111-4111-8111-111111111111";

function input(clientRequestId = randomUUID()): UploadInput {
  return {
    orgId: ORG,
    clientRequestId,
    sourceType: "session_notes",
    file: { name: "camp notes.txt", type: "text/plain", body: new Blob(["notes"]) },
  };
}

describe("registerUpload", () => {
  it("stores the file, creates the submission and returns 202", async () => {
    const db = new FakeSupabase();
    const upload = input();

    const result = await registerUpload(db.asClient(), upload);

    expect(result.status).toBe(202);
    expect(db.rows).toHaveLength(1);
    expect(db.rows[0]).toMatchObject({
      org_id: ORG,
      client_request_id: upload.clientRequestId,
      redaction_status: "processing",
    });
    expect([...db.files.keys()]).toEqual([db.rows[0].storage_path]);
    expect(db.rows[0].storage_path).toMatch(new RegExp(`^${ORG}/.+-camp_notes\\.txt$`));
  });

  it("a second POST with the same client_request_id creates nothing new", async () => {
    const db = new FakeSupabase();
    const upload = input();

    const first = await registerUpload(db.asClient(), upload);
    const second = await registerUpload(db.asClient(), upload);

    expect(first.status).toBe(202);
    expect(second.status).toBe(200);
    expect(second.body).toMatchObject({ submission_id: db.rows[0].id, duplicate: true });
    expect(db.rows).toHaveLength(1);
    expect(db.files.size).toBe(1); // the repeat didn't even store a file
  });

  it("two simultaneous POSTs with the same id still create one submission", async () => {
    const db = new FakeSupabase();
    const upload = input();

    // Both requests check for an existing row before either inserts, so the
    // up-front lookup can't stop the second one; the unique constraint does.
    const results = await Promise.all([
      registerUpload(db.asClient(), upload),
      registerUpload(db.asClient(), upload),
    ]);

    expect(results.map((r) => r.status).sort()).toEqual([200, 202]);
    const ids = results.map((r) => ("submission_id" in r.body ? r.body.submission_id : null));
    expect(new Set(ids)).toEqual(new Set([db.rows[0].id]));
    expect(db.rows).toHaveLength(1);
    expect(db.files.size).toBe(1); // the loser's file was removed again
    expect(db.removed).toHaveLength(1);
  });

  it("different ids are different uploads", async () => {
    const db = new FakeSupabase();

    await registerUpload(db.asClient(), input());
    await registerUpload(db.asClient(), input());

    expect(db.rows).toHaveLength(2);
  });

  it("removes the stored file when the insert fails for another reason", async () => {
    const db = new FakeSupabase();
    db.failNextInsert = { code: "42501", message: "permission denied" };

    const result = await registerUpload(db.asClient(), input());

    expect(result.status).toBe(400);
    expect(db.rows).toHaveLength(0);
    expect(db.files.size).toBe(0);
  });

  it("creates no submission when the file can't be stored", async () => {
    const db = new FakeSupabase();
    db.failNextUpload = { message: "bucket not found" };

    const result = await registerUpload(db.asClient(), input());

    expect(result).toEqual({
      status: 400,
      body: { error: "The file could not be stored: bucket not found" },
    });
    expect(db.rows).toHaveLength(0);
  });
});
