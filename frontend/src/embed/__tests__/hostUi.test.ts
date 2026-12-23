// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { parseGuestMessage } from '../mount';
import {
  applyStepPatch, claimedStep, handleHostUiMessage, hostConfirm, hostHandles, relayToast, resetHostUi,
  routeToastsToHost, stepPanelFields, stepPanelValues,
} from '../hostUi';

const A = 'https://a.example';
const msg = (type: string, payload: object) => ({ ns: 'huf.flow.embed', v: 1, type, payload });
const GRANT = { type: 'object', properties: {
  amount: { type: 'integer' }, reason_code: { type: 'string' },
  caps: { type: 'object', properties: { total: { type: 'integer' }, member: { type: 'integer' } } },
  rules: { type: 'array' },
} };

function framed() {
  const postMessage = vi.fn();
  vi.spyOn(window, 'parent', 'get').mockReturnValue({ postMessage } as unknown as Window);
  (window as unknown as { frappe: unknown }).frappe = { boot: { huf_embed: { allowed_origins: [A] } } };
  return postMessage;
}

afterEach(() => { resetHostUi(); vi.restoreAllMocks(); });

describe('step panel fields', () => {
  it('gives built-ins a fixed list and only the embedding app its schema scalars', () => {
    expect(Object.keys(stepPanelFields('send.message', 'happiol'))).toEqual(['template', 'language', 'category']);
    expect(Object.keys(stepPanelFields('happiol.grant_points', 'happiol', GRANT))).toEqual(['amount', 'reason_code', 'caps.total', 'caps.member']);
    expect(stepPanelFields('other.grant_points', 'happiol', GRANT)).toEqual({});
    expect(stepPanelFields('code.run', 'happiol')).toEqual({});
  });

  it('reads scalars only and applies a valid patch, refusing any bad key or value', () => {
    const fields = stepPanelFields('happiol.grant_points', 'happiol', GRANT);
    const cfg = { type: 'unknown', backend_type: 'happiol.grant_points', amount: 5, caps: { total: 100 }, rules: ['x'] };
    expect(stepPanelValues(cfg, fields)).toEqual({ amount: 5, 'caps.total': 100 });
    expect(applyStepPatch(cfg, { 'caps.total': 50, amount: null }, fields)).toEqual(
      { type: 'unknown', backend_type: 'happiol.grant_points', caps: { total: 50 }, rules: ['x'] });
    expect(applyStepPatch(cfg, { amount: 1.5 }, fields)).toBeNull();
    expect(applyStepPatch(cfg, { backend_type: 'code.run' }, fields)).toBeNull();
    expect(applyStepPatch(cfg, { rules: 'x' }, fields)).toBeNull();
    const send = stepPanelFields('send.message', 'happiol');
    expect(applyStepPatch({}, { category: 'promo' }, send)).toBeNull();
    expect(applyStepPatch({}, { template: 'welcome_v2' }, send)).toEqual({ template: 'welcome_v2' });
  });
});

describe('host messages', () => {
  it('enables only listed features and ignores step messages without step_panel', () => {
    expect(handleHostUiMessage(msg('host.init', { host_ui: ['toast', 'evil'] }))).toBe(true);
    expect(hostHandles('toast')).toBe(true);
    expect(hostHandles('step_panel')).toBe(false);
    expect(handleHostUiMessage(msg('host.step_panel', { node_id: 'n1', owned: true }))).toBe(false);
    handleHostUiMessage(msg('host.init', { host_ui: ['step_panel'] }));
    expect(handleHostUiMessage(msg('host.step_panel', { node_id: 'n1', owned: true }))).toBe(true);
    expect(claimedStep()).toBe('n1');
    expect(handleHostUiMessage({ ...msg('host.step_panel', { node_id: 'n1', owned: false }), v: 2 })).toBe(false);
  });

  it('relays plain toasts only, and falls back in the frame otherwise', () => {
    const post = framed();
    const original = vi.fn(() => 'id');
    const target: Record<string, unknown> = { success: original };
    routeToastsToHost(target);
    (target.success as (m: unknown) => unknown)('Saved');
    expect(original).toHaveBeenCalledTimes(1);  // host does not show toasts yet
    handleHostUiMessage(msg('host.init', { host_ui: ['toast'] }));
    (target.success as (m: unknown) => unknown)('Saved');
    expect(original).toHaveBeenCalledTimes(1);
    expect(post.mock.calls[0][0]).toMatchObject({ type: 'guest.toast', payload: { kind: 'success', title: 'Saved' } });
    expect(relayToast('message', 'Step removed', { action: { label: 'Undo' } })).toBe(false);
  });

  it('resolves a confirm from the matching answer only', async () => {
    const post = framed();
    expect(hostConfirm('delete_step')).toBeNull();
    handleHostUiMessage(msg('host.init', { host_ui: ['confirm'] }));
    const answer = hostConfirm('delete_steps', 3)!;
    const sent = post.mock.calls[0][0];
    expect(sent).toMatchObject({ type: 'guest.confirm', payload: { kind: 'delete_steps', count: 3 } });
    expect(handleHostUiMessage(msg('host.confirm_result', { request_id: 'nope', ok: true }))).toBe(false);
    handleHostUiMessage(msg('host.confirm_result', { request_id: sent.payload.request_id, ok: true }));
    await expect(answer).resolves.toBe(true);
  });
});

describe('host side validation of 1.2 guest messages', () => {
  it('accepts the new messages and drops malformed ones', () => {
    expect(parseGuestMessage(msg('guest.step_selected', { node_id: 'n', type: 'send.message', config: { template: 't' }, can_edit: true }))?.event).toBe('step-selected');
    expect(parseGuestMessage(msg('guest.step_selected', { node_id: null }))?.detail).toEqual({ node_id: null });
    expect(parseGuestMessage(msg('guest.step_selected', { node_id: 'n', config: { x: { nested: 1 } } }))).toBeNull();
    expect(parseGuestMessage(msg('guest.toast', { kind: 'error', title: 'Could not save' }))?.event).toBe('toast');
    expect(parseGuestMessage(msg('guest.toast', { kind: 'html', title: 'x' }))).toBeNull();
    expect(parseGuestMessage(msg('guest.confirm', { request_id: 'c1', kind: 'delete_flow' }))).toBeNull();
  });
});
