/**
 * Minimal guest side of the embed message protocol (docs/flow/BUILDER_EMBED.md,
 * section 4). Payloads are ids, numbers, booleans and fixed enums, never flow
 * content or server text (G4).
 */

export type NavigateTarget =
  | 'flow_list' | 'connections' | 'providers' | 'gateways' | 'procedure'
  /** A run of this flow; the only target that carries an id (`run_id`). */
  | 'run'
  /** The host's approval list. */
  | 'approvals';

export type NavigatePayload = { target: Exclude<NavigateTarget, 'run'> } | { target: 'run'; run_id: string };

export type ErrorCode =
  | 'session_expired' | 'not_permitted' | 'not_found' | 'unknown_app'
  | 'load_failed' | 'save_failed' | 'publish_refused'
  /** Sent by `<huf-flow-builder>` only: the frame's contract does not satisfy the host's `contract` attribute. */
  | 'contract_mismatch';

export type FlowStatusName = 'Draft' | 'Active';

type GuestMessage = {
  /** `contract`: EMBED_CONTRACT of this build (contract 1.1). */
  'guest.ready': { contract: string };
  'guest.loaded': { flow_id: string; version: number; status: FlowStatusName; can_write: boolean };
  'guest.dirty': { flow_id: string; dirty: boolean };
  'guest.saved': { flow_id: string; version: number; unfinished: number };
  'guest.publish_state': { flow_id: string; status: FlowStatusName };
  'guest.navigate': NavigatePayload;
  'guest.error': { code: ErrorCode; flow_id?: string };
  /** Contract 1.2, host_ui `step_panel`: the selected step (null: none), with the fields a host panel may show. */
  'guest.step_selected': { node_id: string | null; type?: string; config?: Record<string, string | number | boolean | null>; can_edit?: boolean };
  /** Contract 1.2, host_ui `toast`: a plain editor toast for the host to show. */
  'guest.toast': { kind: 'success' | 'error' | 'info' | 'warning'; title: string; description?: string };
  /** Contract 1.2, host_ui `confirm`: the host asks and answers with `host.confirm_result`. */
  'guest.confirm': { request_id: string; kind: 'delete_step' | 'delete_steps' | 'delete_connection'; count?: number };
};

/** The origin that answered with `host.init`; until then every allowed origin is tried. */
let hostOrigin: string | null = null;

export function setHostOrigin(origin: string | null) {
  hostOrigin = origin;
}

export function isEmbedPath(pathname: string = window.location.pathname): boolean {
  return /^\/+huf\/+embed(\/|$)/i.test(pathname);
}

/** Boot data the server adds only to embed responses, after its frame and access checks. */
export function embedBoot(): { allowed_origins: string[] } | null {
  const boot = (window as unknown as {
    frappe?: { boot?: { huf_embed?: { allowed_origins?: unknown } } };
  }).frappe?.boot?.huf_embed;
  const origins = boot?.allowed_origins;
  if (!Array.isArray(origins)) return null;
  return { allowed_origins: origins.filter((o): o is string => typeof o === 'string' && o !== '*') };
}

/** The browser-reported parent origin (ancestorOrigins, else referrer), or null. */
function parentOrigin(): string | null {
  const ancestor = window.location.ancestorOrigins?.[0];
  if (ancestor) return ancestor;
  try {
    return document.referrer ? new URL(document.referrer).origin : null;
  } catch {
    return null;
  }
}

/**
 * Behind a TLS proxy the server may list `http://host` while the parent is `https://host`.
 * Add the parent's origin only when it equals an allowed origin's host with an http->https upgrade.
 */
export function withParentOrigin(allowed: string[]): string[] {
  const parent = parentOrigin();
  if (!parent || allowed.includes(parent)) return allowed;
  try {
    const p = new URL(parent);
    if (p.protocol !== 'https:') return allowed;
    const upgraded = allowed.some((o) => {
      const u = new URL(o);
      return u.protocol === 'http:' && u.host === p.host;
    });
    return upgraded ? [...allowed, p.origin] : allowed;
  } catch {
    return allowed;
  }
}

/** The one origin set every embed listener and sender trusts: the boot list plus the same-host https upgrade of the parent. */
export function trustedHostOrigins(): string[] {
  return withParentOrigin(embedBoot()?.allowed_origins ?? []);
}

/** After `host.init`, post to that origin only; before it, to each allowed one (the browser drops mismatches). */
export function postToHost<T extends keyof GuestMessage>(type: T, payload: GuestMessage[T]): void {
  if (window.parent === window) return;
  const allowed = trustedHostOrigins();
  for (const origin of hostOrigin && allowed.includes(hostOrigin) ? [hostOrigin] : allowed) {
    window.parent.postMessage({ ns: 'huf.flow.embed', v: 1, type, payload }, origin);
  }
}

/** What an app-owned flow allows in the frame (server boot, H-W7-09). Booleans and fixed values only. */
export interface EmbedPolicy {
  publish: 'host';
  test: 'dry_run';
  can_edit: boolean;
  can_test: boolean;
  can_approve: boolean;
}

/** The policy for an app-owned flow, or null for a Huf-native flow or outside the embed. */
export function embedPolicy(): EmbedPolicy | null {
  if (!embedBoot()) return null;
  const policy = (window as unknown as {
    frappe?: { boot?: { huf_embed?: { policy?: Record<string, unknown> } } };
  }).frappe?.boot?.huf_embed?.policy;
  if (!policy || typeof policy !== 'object') return null;
  return {
    publish: 'host',
    test: 'dry_run',
    can_edit: policy.can_edit === true,
    can_test: policy.can_test === true,
    can_approve: policy.can_approve === true,
  };
}
