/**
 * Typed DeskAI canvas artifacts (contract version 1).
 *
 * The payload is the JSON body of a persisted conversation Artifact row. It
 * comes from a model-influenced source, so nothing here is trusted: every
 * object is checked against an exact allowlist of fields, unknown versions,
 * kinds and fields are rejected, and values are limited to plain scalars that
 * the renderers draw as text. Model HTML or script is never part of a payload.
 */

export const DESKAI_ARTIFACT_VERSION = 1;
export const DESKAI_KINDS = [
  'draft_diff',
  'record',
  'report_result',
  'studio_preview',
  'error',
] as const;
export type DeskAiKind = (typeof DESKAI_KINDS)[number];

/** Plain label for the canvas header badge; never the storage type ("text"). */
export const DESKAI_KIND_LABEL: Record<DeskAiKind, string> = {
  draft_diff: 'Draft diff',
  record: 'Record',
  report_result: 'Report result',
  studio_preview: 'Studio preview',
  error: 'Error',
};

/** Badge for a denied state: the person lacks access, which is not a fault. */
export const DESKAI_DENIED_LABEL = 'No access';

export interface DeskAiTarget {
  doctype: string;
  docname: string;
  revision: string;
}

interface Base {
  version: 1;
  id: string;
  /** Conversation the artifact was produced in; must match the stored row. */
  conversation: string;
  title?: string;
}

export interface DraftDiffChange {
  label: string;
  before: string | null;
  after: string;
}
export interface DraftDiffArtifact extends Base {
  kind: 'draft_diff';
  target: DeskAiTarget;
  state: 'pending' | 'accepted' | 'stale';
  changes: DraftDiffChange[];
}

export type Scalar = string | number | boolean | null;
export interface RecordArtifact extends Base {
  kind: 'record';
  target: DeskAiTarget;
  fields: Array<{ label: string; value: Scalar }>;
}

export interface ReportResultArtifact extends Base {
  kind: 'report_result';
  target: DeskAiTarget;
  columns: string[];
  rows: Scalar[][];
  truncated: boolean;
}

export interface StudioPreviewArtifact extends Base {
  kind: 'studio_preview';
  target: DeskAiTarget;
  /** Same-origin path, already validated to the Studio preview routes. */
  url: string;
}

export interface ErrorArtifact extends Base {
  kind: 'error';
  target?: DeskAiTarget;
  code: string;
  message: string;
  retryable: boolean;
}

export type DeskAiArtifact =
  | DraftDiffArtifact
  | RecordArtifact
  | ReportResultArtifact
  | StudioPreviewArtifact
  | ErrorArtifact;

export type ParseResult =
  | { ok: true; artifact: DeskAiArtifact }
  | { ok: false; reason: 'not_deskai' | 'invalid'; message: string };

const MAX_TEXT = 5000;
const MAX_LABEL = 140;
const MAX_ITEMS = 50;
const MAX_COLUMNS = 30;
const MAX_ROWS = 100;
const ID = /^[A-Za-z0-9_.:-]{1,140}$/;
const CODE = /^[a-z][a-z0-9_]{0,63}$/;
/** Preview routes that Studio serves; anything else is refused. */
const PREVIEW_PATH = /^\/(dev|studio)\/[^\s]+$/;

/** Error codes the renderer treats as a permission or policy denial. */
export const DENIED_CODES = new Set([
  'permission_denied',
  'developer_mode_off',
  'administrator_required',
  'page_create_denied',
  'module_blocked',
  'action_not_allowed',
  'policy_disabled',
]);

class Invalid extends Error {}

function fail(message: string): never {
  throw new Invalid(message);
}

function obj(value: unknown, what: string): Record<string, unknown> {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    fail(`${what} must be an object`);
  }
  return value as Record<string, unknown>;
}

function exact(
  value: Record<string, unknown>,
  required: string[],
  optional: string[],
  what: string
) {
  const allowed = new Set([...required, ...optional]);
  for (const key of Object.keys(value)) {
    if (!allowed.has(key)) fail(`${what} has an unrecognized field: ${key}`);
  }
  for (const key of required) {
    if (!(key in value)) fail(`${what} is missing ${key}`);
  }
}

function text(value: unknown, what: string, max = MAX_TEXT, allowEmpty = false): string {
  if (typeof value !== 'string' || value.length > max || (!allowEmpty && !value.trim())) {
    fail(`${what} must be text of 1-${max} characters`);
  }
  return value;
}

function scalar(value: unknown, what: string): Scalar {
  if (value === null || typeof value === 'boolean') return value;
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.length <= MAX_TEXT) return value;
  return fail(`${what} must be a plain value`);
}

function list(value: unknown, what: string, max: number): unknown[] {
  if (!Array.isArray(value) || value.length === 0 || value.length > max) {
    fail(`${what} must have 1-${max} entries`);
  }
  return value;
}

function target(value: unknown): DeskAiTarget {
  const t = obj(value, 'target');
  exact(t, ['doctype', 'docname', 'revision'], [], 'target');
  return {
    doctype: text(t.doctype, 'target.doctype', MAX_LABEL),
    docname: text(t.docname, 'target.docname', MAX_LABEL),
    revision: text(t.revision, 'target.revision', MAX_LABEL),
  };
}

/**
 * Decode a path repeatedly (up to a fixed depth) and return it with backslashes
 * normalised to slashes. Null on any traversal, malformed escape, or if it never settles.
 */
function decodedPath(pathname: string): string | null {
  let current = pathname;
  for (let i = 0; i < 6; i += 1) {
    const flat = current.replace(/\\/g, '/');
    if (flat.split('/').some((seg) => seg === '..' || seg === '.')) return null;
    if (flat.includes('..')) return null;
    let next: string;
    try {
      next = decodeURIComponent(flat);
    } catch {
      return null;
    }
    if (next === flat) return flat;
    current = next;
  }
  return null;
}

/** Accept only a same-origin Studio preview path; never an absolute foreign URL. */
export function safePreviewUrl(raw: unknown, origin: string): string | null {
  if (typeof raw !== 'string' || raw.length > 500) return null;
  let parsed: URL;
  try {
    parsed = new URL(raw, origin);
  } catch {
    return null;
  }
  if (parsed.origin !== origin || parsed.username || parsed.password) return null;
  const path = decodedPath(parsed.pathname);
  if (path === null || !PREVIEW_PATH.test(path)) return null;
  return `${parsed.pathname}${parsed.search}`;
}

function build(data: Record<string, unknown>, origin: string): DeskAiArtifact {
  if (data.version !== DESKAI_ARTIFACT_VERSION) fail('Unsupported artifact version');
  const kind = data.kind;
  if (typeof kind !== 'string' || !(DESKAI_KINDS as readonly string[]).includes(kind)) {
    fail('Unsupported artifact kind');
  }
  const base = ['version', 'kind', 'id', 'conversation'];
  const common = (): Base => ({
    version: 1,
    id: ID.test(String(data.id)) ? (data.id as string) : fail('id is malformed'),
    conversation: text(data.conversation, 'conversation', MAX_LABEL),
    ...(data.title === undefined ? {} : { title: text(data.title, 'title', MAX_LABEL) }),
  });

  switch (kind as DeskAiKind) {
    case 'draft_diff': {
      exact(data, [...base, 'target', 'state', 'changes'], ['title'], 'draft_diff');
      if (!['pending', 'accepted', 'stale'].includes(String(data.state))) fail('state is invalid');
      const changes = list(data.changes, 'changes', MAX_ITEMS).map((entry) => {
        const c = obj(entry, 'change');
        exact(c, ['label', 'before', 'after'], [], 'change');
        return {
          label: text(c.label, 'change.label', MAX_LABEL),
          before: c.before === null ? null : text(c.before, 'change.before', MAX_TEXT, true),
          after: text(c.after, 'change.after', MAX_TEXT, true),
        };
      });
      return {
        ...common(),
        kind: 'draft_diff',
        target: target(data.target),
        state: data.state as DraftDiffArtifact['state'],
        changes,
      };
    }
    case 'record': {
      exact(data, [...base, 'target', 'fields'], ['title'], 'record');
      const fields = list(data.fields, 'fields', MAX_ITEMS * 2).map((entry) => {
        const f = obj(entry, 'field');
        exact(f, ['label', 'value'], [], 'field');
        return { label: text(f.label, 'field.label', MAX_LABEL), value: scalar(f.value, 'field.value') };
      });
      return { ...common(), kind: 'record', target: target(data.target), fields };
    }
    case 'report_result': {
      exact(data, [...base, 'target', 'columns', 'rows'], ['title', 'truncated'], 'report_result');
      const columns = list(data.columns, 'columns', MAX_COLUMNS).map((c) =>
        text(c, 'column', MAX_LABEL)
      );
      const rows = (Array.isArray(data.rows) ? data.rows : fail('rows must be a list'));
      if (rows.length > MAX_ROWS) fail(`rows must have at most ${MAX_ROWS} entries`);
      const cells = rows.map((row) => {
        if (!Array.isArray(row) || row.length !== columns.length) fail('row does not match columns');
        return row.map((cell) => scalar(cell, 'cell'));
      });
      if (data.truncated !== undefined && typeof data.truncated !== 'boolean') fail('truncated must be a boolean');
      return {
        ...common(),
        kind: 'report_result',
        target: target(data.target),
        columns,
        rows: cells,
        truncated: data.truncated === true,
      };
    }
    case 'studio_preview': {
      exact(data, [...base, 'target', 'url'], ['title'], 'studio_preview');
      const url = safePreviewUrl(data.url, origin);
      if (!url) fail('Preview address is not an approved Studio route');
      return { ...common(), kind: 'studio_preview', target: target(data.target), url };
    }
    default: {
      exact(data, [...base, 'code', 'message'], ['title', 'target', 'retryable'], 'error');
      if (!CODE.test(String(data.code))) fail('code is malformed');
      if (data.retryable !== undefined && typeof data.retryable !== 'boolean') fail('retryable must be a boolean');
      return {
        ...common(),
        kind: 'error',
        ...(data.target === undefined ? {} : { target: target(data.target) }),
        code: data.code as string,
        message: text(data.message, 'message', 500),
        retryable: data.retryable === true,
      };
    }
  }
}

/**
 * Cheap check used to route a persisted artifact: a JSON object carrying both
 * `version` and `kind`. Anything else stays with the existing renderers.
 */
export function looksLikeDeskAiArtifact(content: string | undefined | null): boolean {
  if (!content || content[0] !== '{') return false;
  try {
    const data = JSON.parse(content);
    return typeof data === 'object' && data !== null && 'kind' in data && 'version' in data;
  } catch {
    return false;
  }
}

export function parseDeskAiArtifact(
  content: string | undefined | null,
  origin: string = typeof window === 'undefined' ? 'http://localhost' : window.location.origin
): ParseResult {
  if (!looksLikeDeskAiArtifact(content)) {
    return { ok: false, reason: 'not_deskai', message: 'Not a DeskAI artifact' };
  }
  try {
    return { ok: true, artifact: build(JSON.parse(content as string), origin) };
  } catch (error) {
    const message = error instanceof Invalid ? error.message : 'Artifact could not be read';
    return { ok: false, reason: 'invalid', message };
  }
}
