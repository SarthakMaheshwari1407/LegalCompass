import { NextResponse } from "next/server";
import type { z } from "zod";

type ParseResult<T> =
  | { ok: true; data: T }
  | { ok: false; response: NextResponse };

/**
 * Read a JSON request body and validate it with a zod schema.
 * Returns 400 for invalid JSON and 422 (with the first issue) for a body that
 * doesn't match the schema.
 */
export async function parseJson<S extends z.ZodTypeAny>(
  request: Request,
  schema: S,
): Promise<ParseResult<z.infer<S>>> {
  let payload: unknown;
  try {
    payload = await request.json();
  } catch {
    return {
      ok: false,
      response: NextResponse.json({ error: "Request body must be valid JSON." }, { status: 400 }),
    };
  }

  const parsed = schema.safeParse(payload);
  if (!parsed.success) {
    const message = parsed.error.issues[0]?.message ?? "Invalid request.";
    return { ok: false, response: NextResponse.json({ error: message }, { status: 422 }) };
  }
  return { ok: true, data: parsed.data };
}
