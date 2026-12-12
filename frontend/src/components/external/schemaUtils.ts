/** Client-side checks for the schema editor. The server stays the authority (draft 2020-12). */

export type SchemaParse =
  | { ok: true; value: Record<string, unknown> | null }
  | { ok: false; error: string };

export const MAX_SCHEMA_BYTES = 64 * 1024;

function hasRemoteRef(node: unknown): boolean {
  if (Array.isArray(node)) return node.some(hasRemoteRef);
  if (node && typeof node === 'object') {
    const obj = node as Record<string, unknown>;
    if (typeof obj.$ref === 'string' && !obj.$ref.startsWith('#')) return true;
    return Object.values(obj).some(hasRemoteRef);
  }
  return false;
}

/** Empty text is valid and means "not set". */
export function parseSchemaText(text: string, opts: { requireObject: boolean }): SchemaParse {
  if (!text.trim()) return { ok: true, value: null };
  if (text.length > MAX_SCHEMA_BYTES) return { ok: false, error: 'Schema is larger than 64 KB.' };
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch (e) {
    return { ok: false, error: `Not valid JSON: ${e instanceof Error ? e.message : 'parse error'}` };
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return { ok: false, error: 'A schema must be a JSON object.' };
  }
  const schema = parsed as Record<string, unknown>;
  if (hasRemoteRef(schema)) return { ok: false, error: 'Remote $ref is not allowed.' };
  if (opts.requireObject && schema.type !== 'object') {
    return { ok: false, error: "The top-level type must be 'object'." };
  }
  return { ok: true, value: schema };
}

/** One-line summary for a stored schema: "3 fields (1 required)", "any object", "not set". */
export function summarizeSchema(raw: string | null | undefined): string {
  if (!raw || !raw.trim()) return 'not set';
  let schema: unknown;
  try {
    schema = JSON.parse(raw);
  } catch {
    return 'invalid';
  }
  if (!schema || typeof schema !== 'object') return 'invalid';
  const s = schema as { properties?: Record<string, unknown>; required?: unknown[] };
  const count = s.properties ? Object.keys(s.properties).length : 0;
  if (count === 0) return 'any object';
  const required = Array.isArray(s.required) ? s.required.length : 0;
  const noun = count === 1 ? 'field' : 'fields';
  return required ? `${count} ${noun} (${required} required)` : `${count} ${noun}`;
}

export const CAPABILITY_KEY_RE = /^[a-z0-9][a-z0-9_.-]{0,62}[a-z0-9]$|^[a-z0-9]$/;
