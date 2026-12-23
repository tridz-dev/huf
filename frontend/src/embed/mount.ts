import { contractSatisfies } from './contract';

/**
 * Host side of the embedded flow builder (docs/flow/BUILDER_EMBED.md, sections 4 and 7): creates the iframe, relays
 * the guest's messages and sends appearance. No framework imports: this is bundled on its own for host pages.
 */

export interface MountOptions {
  flow: string;
  app: string;
  /** Origin that serves Huf; default: the host page's origin. */
  srcOrigin?: string;
  mode?: 'light' | 'dark';
  tokens?: Record<string, string>;
  run?: string;
  /** Contract version the host was written for (`major.minor`); a frame that does not satisfy it is refused. */
  contract?: string;
  /** Contract 1.2: editor UI the host shows itself (`toast`, `confirm`, `step_panel`), sent in `host.init`. */
  hostUi?: string[];
}

export type MountEvent = 'ready' | 'loaded' | 'dirty' | 'saved' | 'publish-state' | 'navigate' | 'error'
  | 'step-selected' | 'toast' | 'confirm';

export interface MountHandle {
  /** Changes of flow, app, srcOrigin or run reload the frame; mode and tokens are sent to it. */
  update(options: MountOptions): void;
  destroy(): void;
  /** Contract 1.2 `step_panel`: the host shows (owned) or stops showing its panel for this step. */
  stepPanel(nodeId: string | null, owned: boolean): void;
  /** Contract 1.2 `step_panel`: changes fields of a step in the unsaved flow (the frame checks them; it never saves). */
  stepPatch(nodeId: string, config: Record<string, string | number | boolean | null>): void;
  /** Contract 1.2 `confirm`: the answer to a `confirm` event. */
  confirmResult(requestId: string, ok: boolean): void;
}

const NAMESPACE = 'huf.flow.embed';
const MAX_MESSAGE_BYTES = 8 * 1024;
const READY_TIMEOUT_MS = 20_000;

type Check = (value: unknown) => boolean;
const text: Check = (v) => typeof v === 'string';
const count: Check = (v) => typeof v === 'number' && Number.isFinite(v);
const flag: Check = (v) => typeof v === 'boolean';
const oneOf = (...values: string[]): Check => (v) => typeof v === 'string' && values.includes(v);
const status = oneOf('Draft', 'Active');
const optional = (check: Check): Check => (v) => v === undefined || check(v);
const shortText = (max: number): Check => (v) => typeof v === 'string' && v.length > 0 && v.length <= max;
const scalars: Check = (v) => typeof v === 'object' && v !== null && !Array.isArray(v) && Object.keys(v).length <= 30
  && Object.values(v).every((x) => x === null || typeof x === 'boolean' || (typeof x === 'number' && Number.isFinite(x)) || (typeof x === 'string' && x.length <= 300));

/** Guest message type -> [DOM event, the exact payload keys and their checks]. */
const GUEST_MESSAGES: Record<string, [MountEvent, Record<string, Check>]> = {
  // Frames before contract 1.1 send no version.
  'guest.ready': ['ready', { contract: optional(text) }],
  'guest.loaded': ['loaded', { flow_id: text, version: count, status, can_write: flag }],
  'guest.dirty': ['dirty', { flow_id: text, dirty: flag }],
  'guest.saved': ['saved', { flow_id: text, version: count, unfinished: count }],
  'guest.publish_state': ['publish-state', { flow_id: text, status }],
  'guest.navigate': ['navigate', {
    target: oneOf('flow_list', 'connections', 'providers', 'gateways', 'procedure', 'run', 'approvals'),
    run_id: optional(text),
  }],
  'guest.error': ['error', {
    code: oneOf('session_expired', 'not_permitted', 'not_found', 'unknown_app', 'load_failed', 'save_failed', 'publish_refused', 'contract_mismatch'),
    flow_id: optional(text),
  }],
  'guest.step_selected': ['step-selected', {
    node_id: (v) => v === null || shortText(140)(v), type: optional(shortText(140)), config: optional(scalars), can_edit: optional(flag),
  }],
  'guest.toast': ['toast', { kind: oneOf('success', 'error', 'info', 'warning'), title: shortText(300), description: optional(shortText(300)) }],
  'guest.confirm': ['confirm', {
    request_id: shortText(40), kind: oneOf('delete_step', 'delete_steps', 'delete_connection'), count: optional(count),
  }],
};

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/** The DOM event and a copy of the known payload keys, or null for anything that is not a valid guest message. */
export function parseGuestMessage(data: unknown): { event: MountEvent; detail: Record<string, unknown> } | null {
  if (!isObject(data) || data.ns !== NAMESPACE || data.v !== 1 || !isObject(data.payload)) return null;
  if (typeof data.type !== 'string' || !Object.prototype.hasOwnProperty.call(GUEST_MESSAGES, data.type)) return null;
  try {
    if (new TextEncoder().encode(JSON.stringify(data)).length > MAX_MESSAGE_BYTES) return null;
  } catch {
    return null;
  }
  const [event, shape] = GUEST_MESSAGES[data.type];
  const detail: Record<string, unknown> = {};
  for (const [key, check] of Object.entries(shape)) {
    const value = data.payload[key];
    if (!check(value)) return null;
    if (value !== undefined) detail[key] = value && typeof value === 'object' ? { ...value } : value;
  }
  // A run id comes only with the `run` target, and that target always has one.
  if (event === 'navigate' && (detail.target === 'run') !== (typeof detail.run_id === 'string' && detail.run_id !== '')) return null;
  return { event, detail };
}

function base64url(value: string): string {
  const bytes = new TextEncoder().encode(value);
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export function buildFrameUrl({ flow, app, srcOrigin, mode, tokens, run }: MountOptions): URL {
  const url = new URL(`/huf/embed/flow/${encodeURIComponent(flow)}`, srcOrigin || window.location.origin);
  url.searchParams.set('app', app);
  if (mode) url.searchParams.set('mode', mode);
  if (tokens) url.searchParams.set('theme', base64url(JSON.stringify(tokens)));
  if (run) url.searchParams.set('run', run);
  return url;
}

const frameKey = ({ flow, app, srcOrigin, run, contract, hostUi }: MountOptions) => JSON.stringify([flow, app, srcOrigin, run, contract, hostUi ?? []]);

export function mountFlowBuilder(
  container: HTMLElement | ShadowRoot,
  initial: MountOptions,
  emit: (event: MountEvent, detail: Record<string, unknown>) => void,
): MountHandle {
  let options = initial;
  let frame: HTMLIFrameElement | null = null;
  let fallback: HTMLElement | null = null;
  let origin = '';
  let ready = false;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const clear = () => {
    clearTimeout(timer);
    frame?.remove();
    fallback?.remove();
    frame = null;
    fallback = null;
    ready = false;
  };

  const post = (type: string, payload: Record<string, unknown>) => {
    frame?.contentWindow?.postMessage({ ns: NAMESPACE, v: 1, type, payload }, origin);
  };
  const send = (type: 'host.init' | 'host.theme') => {
    const payload: Record<string, unknown> = { mode: options.mode, tokens: options.tokens ?? {} };
    if (type === 'host.init' && options.hostUi?.length) payload.host_ui = [...options.hostUi];
    post(type, payload);
  };

  const showFailure = (code: 'load_failed' | 'contract_mismatch' = 'load_failed') => {
    clear();
    fallback = document.createElement('div');
    fallback.setAttribute('role', 'alert');
    const message = document.createElement('p');
    message.textContent = code === 'contract_mismatch'
      ? 'The flow editor version does not match this page. Update Huf or this app.'
      : 'The flow editor could not be loaded.';
    fallback.append(message);
    if (code === 'load_failed') {
      const retry = document.createElement('button');
      retry.type = 'button';
      retry.textContent = 'Retry';
      retry.addEventListener('click', load);
      fallback.append(retry);
    }
    container.append(fallback);
    emit('error', { code });
  };

  function load() {
    clear();
    const url = buildFrameUrl(options);
    origin = url.origin;
    frame = document.createElement('iframe');
    frame.title = 'Flow editor';
    frame.src = url.href;
    frame.style.cssText = 'display:block;width:100%;height:100%;border:0';
    container.append(frame);
    timer = setTimeout(() => showFailure(), READY_TIMEOUT_MS);
  }

  const onMessage = (event: MessageEvent) => {
    if (!frame || event.source !== frame.contentWindow || event.origin !== origin) return;
    const message = parseGuestMessage(event.data);
    if (!message) return;
    if (message.event === 'ready') {
      clearTimeout(timer);
      const offered = typeof message.detail.contract === 'string' ? message.detail.contract : '1.0';
      if (options.contract && !contractSatisfies(offered, options.contract)) {
        showFailure('contract_mismatch');
        return;
      }
      ready = true;
      send('host.init');
      emit('ready', { contract: offered });
      return;
    }
    emit(message.event, message.detail);
  };

  window.addEventListener('message', onMessage);
  load();

  return {
    update(next) {
      const previous = options;
      options = next;
      if (frameKey(previous) !== frameKey(next)) load();
      // Before `guest.ready` there is nobody to tell; `host.init` will carry the latest values.
      else if (ready) send('host.theme');
    },
    destroy() {
      window.removeEventListener('message', onMessage);
      clear();
    },
    stepPanel(nodeId, owned) {
      if (ready) post('host.step_panel', { node_id: nodeId, owned });
    },
    stepPatch(nodeId, config) {
      if (ready) post('host.step_patch', { node_id: nodeId, config: { ...config } });
    },
    confirmResult(requestId, ok) {
      if (ready) post('host.confirm_result', { request_id: requestId, ok });
    },
  };
}
