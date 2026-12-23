/**
 * Host-supplied UI for the embedded editor (contract 1.2, docs/flow/BUILDER_EMBED.md section 4.4).
 *
 * A host that lists features in `host.init.host_ui` takes them over:
 * - `toast`: the editor's plain toasts are shown by the host (desk `frappe.show_alert`) instead of in the frame.
 * - `confirm`: the editor's simple delete confirms are asked by the host (desk `frappe.confirm`); the host answers
 *   with `host.confirm_result`. The frame acts only on that answer.
 * - `step_panel`: the frame tells the host which step is selected (`guest.step_selected`, with the few fields a host
 *   panel may show, see `STEP_PANEL_FIELDS`); the host may claim the step (`host.step_panel`) and change those fields
 *   (`host.step_patch`). A patch only edits the unsaved flow: saving stays a user action in the frame.
 *
 * No host message saves, publishes or runs anything.
 */
import { postToHost, trustedHostOrigins } from './bridge';

export type HostUiFeature = 'toast' | 'confirm' | 'step_panel';
export type ConfirmKind = 'delete_step' | 'delete_steps' | 'delete_connection';
export type StepScalar = string | number | boolean | null;
export type StepFieldType = 'string' | 'integer' | 'number' | 'boolean';
export interface StepField { type: StepFieldType; enum?: readonly string[] }

const NAMESPACE = 'huf.flow.embed';
const MAX_MESSAGE_BYTES = 8 * 1024;
const MAX_TEXT = 300;
const FEATURES: readonly HostUiFeature[] = ['toast', 'confirm', 'step_panel'];

/**
 * Built-in steps a host panel may edit, and the fields it may read and set. App steps of the embedding app
 * (`<app>.*`) use the scalar fields of their own config schema instead (`stepPanelFields`).
 */
export const STEP_PANEL_FIELDS: Record<string, Record<string, StepField>> = {
  'send.message': {
    template: { type: 'string' },
    language: { type: 'string' },
    category: { type: 'string', enum: ['marketing', 'service'] },
  },
  'human.approval': {
    approver_type: { type: 'string', enum: ['role', 'user'] },
    approver_role: { type: 'string' },
  },
};

interface SchemaLike { type?: string; enum?: unknown; properties?: Record<string, SchemaLike> }

const scalarField = (prop: SchemaLike | undefined): StepField | null => {
  if (!prop || !['string', 'integer', 'number', 'boolean'].includes(prop.type ?? '')) return null;
  const values = Array.isArray(prop.enum) && prop.enum.every((v) => typeof v === 'string') ? (prop.enum as string[]) : undefined;
  return { type: prop.type as StepFieldType, ...(values ? { enum: values } : {}) };
};

/**
 * The fields a host panel may read and set on a step of `kind`: a fixed list for built-ins; for a step of the
 * embedding `app`, the scalar properties of its schema and the scalar properties one level inside an object
 * property (`caps.total`). Any other step: none.
 */
export function stepPanelFields(kind: string, app: string | null, schema?: SchemaLike): Record<string, StepField> {
  if (Object.prototype.hasOwnProperty.call(STEP_PANEL_FIELDS, kind)) return STEP_PANEL_FIELDS[kind];
  if (!app || !kind.startsWith(`${app}.`) || !schema?.properties) return {};
  const out: Record<string, StepField> = {};
  for (const [key, prop] of Object.entries(schema.properties)) {
    const field = scalarField(prop);
    if (field) out[key] = field;
    else if (prop?.type === 'object' && prop.properties) {
      for (const [inner, innerProp] of Object.entries(prop.properties)) {
        const nested = scalarField(innerProp);
        if (nested) out[`${key}.${inner}`] = nested;
      }
    }
  }
  return out;
}

const read = (config: Record<string, unknown>, path: string): unknown => {
  const [head, tail] = path.split('.', 2);
  const value = config[head];
  if (tail === undefined) return value;
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>)[tail] : undefined;
};

const fits = (field: StepField, value: unknown): value is StepScalar => {
  if (value === null) return true;
  switch (field.type) {
    case 'string':
      return typeof value === 'string' && value.length <= MAX_TEXT && (!field.enum || field.enum.includes(value));
    case 'integer':
      return typeof value === 'number' && Number.isInteger(value);
    case 'number':
      return typeof value === 'number' && Number.isFinite(value);
    case 'boolean':
      return typeof value === 'boolean';
  }
};

/** The current values of `fields` in `config` that a host panel may see (scalars only; anything else is left out). */
export function stepPanelValues(config: Record<string, unknown>, fields: Record<string, StepField>): Record<string, StepScalar> {
  const out: Record<string, StepScalar> = {};
  for (const [key, field] of Object.entries(fields)) {
    const value = read(config, key);
    if (value !== undefined && value !== null && fits(field, value)) out[key] = value;
  }
  return out;
}

/**
 * `config` with a host patch applied, or null when any key is not in `fields` or any value does not fit its field
 * (the whole patch is refused). `null` removes the key.
 */
export function applyStepPatch(
  config: Record<string, unknown>,
  patch: Record<string, unknown>,
  fields: Record<string, StepField>,
): Record<string, unknown> | null {
  const entries = Object.entries(patch);
  if (!entries.length) return null;
  for (const [key, value] of entries) {
    if (!Object.prototype.hasOwnProperty.call(fields, key) || !fits(fields[key], value)) return null;
  }
  const next: Record<string, unknown> = { ...config };
  for (const [key, value] of entries) {
    const [head, tail] = key.split('.', 2);
    if (tail === undefined) {
      if (value === null) delete next[head];
      else next[head] = value;
      continue;
    }
    const inner = next[head] && typeof next[head] === 'object' && !Array.isArray(next[head]) ? { ...(next[head] as Record<string, unknown>) } : {};
    if (value === null) delete inner[tail];
    else inner[tail] = value;
    next[head] = inner;
  }
  return next;
}

// ─── State ────────────────────────────────────────────────────────────

let features = new Set<HostUiFeature>();
let claimed: string | null = null;
const patchListeners = new Set<(nodeId: string, patch: Record<string, unknown>) => void>();
const claimListeners = new Set<() => void>();
const pendingConfirms = new Map<string, (ok: boolean) => void>();
let confirmSeq = 0;

export const hostHandles = (feature: HostUiFeature): boolean => features.has(feature);
/** The step the host shows its own panel for, or null. */
export const claimedStep = (): string | null => claimed;

export function subscribeStepPatch(fn: (nodeId: string, patch: Record<string, unknown>) => void): () => void {
  patchListeners.add(fn);
  return () => { patchListeners.delete(fn); };
}

export function subscribeClaim(fn: () => void): () => void {
  claimListeners.add(fn);
  return () => { claimListeners.delete(fn); };
}

/** For tests: forget everything the host said. */
export function resetHostUi() {
  features = new Set();
  claimed = null;
  pendingConfirms.clear();
  claimListeners.forEach((fn) => fn());
}

const isObject = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
const isId = (v: unknown): v is string => typeof v === 'string' && v.length > 0 && v.length <= 140;

/** Applies one host message about host UI. Returns false for anything that is not one (or fails validation). */
export function handleHostUiMessage(data: unknown): boolean {
  if (!isObject(data) || data.ns !== NAMESPACE || data.v !== 1 || !isObject(data.payload)) return false;
  try {
    if (new TextEncoder().encode(JSON.stringify(data)).length > MAX_MESSAGE_BYTES) return false;
  } catch {
    return false;
  }
  const p = data.payload;
  switch (data.type) {
    case 'host.init': {
      const list = Array.isArray(p.host_ui) ? p.host_ui : [];
      features = new Set(FEATURES.filter((f) => list.includes(f)));
      claimListeners.forEach((fn) => fn());
      return true;
    }
    case 'host.step_panel': {
      if (!(p.node_id === null || isId(p.node_id)) || typeof p.owned !== 'boolean') return false;
      if (!features.has('step_panel')) return false;
      claimed = p.owned && p.node_id ? p.node_id : null;
      claimListeners.forEach((fn) => fn());
      return true;
    }
    case 'host.step_patch': {
      if (!features.has('step_panel') || !isId(p.node_id) || !isObject(p.config)) return false;
      const config = p.config;
      patchListeners.forEach((fn) => fn(p.node_id as string, config));
      return true;
    }
    case 'host.confirm_result': {
      if (!isId(p.request_id) || typeof p.ok !== 'boolean') return false;
      const resolve = pendingConfirms.get(p.request_id);
      if (!resolve) return false;
      pendingConfirms.delete(p.request_id);
      resolve(p.ok);
      return true;
    }
    default:
      return false;
  }
}

/** Listens for host UI messages from the parent (same checks as the theme listener). Returns a function that stops. */
export function initEmbedHostUi(): () => void {
  if (window.parent === window) return () => {};
  const onMessage = (event: MessageEvent) => {
    if (event.source !== window.parent || !trustedHostOrigins().includes(event.origin)) return;
    handleHostUiMessage(event.data);
  };
  window.addEventListener('message', onMessage);
  return () => window.removeEventListener('message', onMessage);
}

// ─── Toasts and confirms ──────────────────────────────────────────────

export type ToastKind = 'success' | 'error' | 'info' | 'warning' | 'message';

/**
 * Sends a toast to the host when it shows toasts and the toast is plain text without an action. True when sent
 * (the frame then shows nothing); false: the caller shows it in the frame.
 */
export function relayToast(kind: ToastKind, message: unknown, data?: unknown): boolean {
  if (!features.has('toast') || typeof message !== 'string' || !message.trim()) return false;
  const extra = isObject(data) ? data : {};
  if (extra.action || extra.cancel) return false;
  const description = typeof extra.description === 'string' ? extra.description.slice(0, MAX_TEXT) : undefined;
  postToHost('guest.toast', {
    kind: kind === 'message' ? 'info' : kind,
    title: message.slice(0, MAX_TEXT),
    ...(description ? { description } : {}),
  });
  return true;
}

/**
 * Asks the host to confirm a fixed kind of action. A promise of the answer, or null when the host does not ask
 * confirms (the caller shows its own dialog). The host words the question from `kind` and `count`.
 */
export function hostConfirm(kind: ConfirmKind, count?: number): Promise<boolean> | null {
  if (!features.has('confirm')) return null;
  const requestId = `c${++confirmSeq}`;
  return new Promise((resolve) => {
    pendingConfirms.set(requestId, resolve);
    postToHost('guest.confirm', { request_id: requestId, kind, ...(count !== undefined ? { count } : {}) });
  });
}

type ToastFn = (message: unknown, data?: unknown) => unknown;

/**
 * Makes the given toast objects (sonner's `toast` and the editor's wrapper) relay plain toasts to the host while it
 * shows toasts. Calls that cannot be relayed go to the original function.
 */
export function routeToastsToHost(...targets: Array<Record<string, unknown>>) {
  for (const target of targets) {
    for (const kind of ['success', 'error', 'info', 'warning', 'message'] as const) {
      const original = target[kind] as ToastFn | undefined;
      if (typeof original !== 'function' || (original as { __hostRelay?: boolean }).__hostRelay) continue;
      const relayed: ToastFn = (message, data) => (relayToast(kind, message, data) ? '' : original(message, data));
      (relayed as { __hostRelay?: boolean }).__hostRelay = true;
      target[kind] = relayed;
    }
  }
}
