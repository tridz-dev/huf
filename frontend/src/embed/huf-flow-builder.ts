/** `<huf-flow-builder>`: the custom element host pages use. A wrapper around `mountFlowBuilder`. */
import { EMBED_CONTRACT } from './contract';
import { mountFlowBuilder, type MountHandle, type MountOptions } from './mount';

function parseTokens(raw: string | null): Record<string, string> | undefined {
  if (!raw) return undefined;
  try {
    const value: unknown = JSON.parse(raw);
    return typeof value === 'object' && value !== null && !Array.isArray(value) ? (value as Record<string, string>) : undefined;
  } catch {
    return undefined;
  }
}

class HufFlowBuilder extends HTMLElement {
  /** The embed contract this bundle and its frame speak; hosts check it before mounting. */
  static readonly contract = EMBED_CONTRACT;
  static observedAttributes = ['flow', 'app', 'src-origin', 'mode', 'theme', 'run', 'contract', 'host-ui'];
  private handle: MountHandle | null = null;

  connectedCallback() {
    this.style.display ||= 'block';
    this.style.height ||= '100%';
    this.sync();
  }

  disconnectedCallback() {
    this.handle?.destroy();
    this.handle = null;
  }

  attributeChangedCallback(_name: string, before: string | null, after: string | null) {
    if (before !== after && this.isConnected) this.sync();
  }

  /** Contract 1.2 (`host-ui` has `step_panel`): show or stop showing the host's panel for a step. */
  stepPanel(nodeId: string | null, owned: boolean) {
    this.handle?.stepPanel(nodeId, owned);
  }

  /** Contract 1.2: change fields of a step in the unsaved flow. The user still saves in the editor. */
  stepPatch(nodeId: string, config: Record<string, string | number | boolean | null>) {
    this.handle?.stepPatch(nodeId, config);
  }

  /** Contract 1.2 (`host-ui` has `confirm`): answer a `confirm` event. */
  confirmResult(requestId: string, ok: boolean) {
    this.handle?.confirmResult(requestId, ok);
  }

  private sync() {
    const flow = this.getAttribute('flow');
    const app = this.getAttribute('app');
    if (!flow || !app) {
      this.disconnectedCallback();
      return;
    }
    const mode = this.getAttribute('mode');
    const options: MountOptions = {
      flow,
      app,
      srcOrigin: this.getAttribute('src-origin') || undefined,
      mode: mode === 'light' || mode === 'dark' ? mode : undefined,
      tokens: parseTokens(this.getAttribute('theme')),
      run: this.getAttribute('run') || undefined,
      contract: this.getAttribute('contract') || undefined,
      hostUi: (this.getAttribute('host-ui') || '').split(/\s+/).filter(Boolean),
    };
    if (this.handle) this.handle.update(options);
    else {
      this.handle = mountFlowBuilder(this, options, (event, detail) => {
        this.dispatchEvent(new CustomEvent(event, { detail }));
      });
    }
  }
}

if (!customElements.get('huf-flow-builder')) customElements.define('huf-flow-builder', HufFlowBuilder);
