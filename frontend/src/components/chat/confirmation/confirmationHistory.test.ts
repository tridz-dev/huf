import { describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/frappe-sdk', () => ({ call: { post: vi.fn(), get: vi.fn() }, db: {}, auth: {}, frappe: {} }));
import type { MessageType } from '../types';
import {
  approvalStateOf,
  extractConfirmationOutcomes,
  parseConfirmationOutcome,
  resolveConfirmations,
} from './confirmationHistory';

const request = (state = 'pending') =>
  JSON.stringify({
    type: 'confirmation_request',
    id: 'CONF-1',
    tool: 'send_notice',
    state,
    summary: { action: 'Send notice' },
    expires_at: '2020-01-01T00:00:00+00:00',
  });
const result = (state: string) =>
  JSON.stringify({ type: 'confirmation_result', id: 'CONF-1', tool: 'send_notice', state, result: {}, message: 'x' });

const row = (key: string, content: string, kind: MessageType['kind'] = 'Tool Result'): MessageType => ({
  key,
  from: 'assistant',
  kind,
  versions: [{ id: key, content }],
});

describe('confirmationHistory', () => {
  it('parses the JSON follow-up and the system-note form, ignores everything else', () => {
    expect(parseConfirmationOutcome(result('denied'))).toEqual({ id: 'CONF-1', state: 'denied' });
    expect(
      parseConfirmationOutcome(`[Confirmation executed: tool 'x'] note {"id":"CONF-1","state":"executed","result":1}`)
    ).toEqual({ id: 'CONF-1', state: 'executed' });
    expect(parseConfirmationOutcome(request())).toBeNull();
    expect(parseConfirmationOutcome('hello')).toBeNull();
    expect(parseConfirmationOutcome(undefined)).toBeNull();
  });

  it('removes follow-ups from the transcript and keeps other messages', () => {
    const msgs = [row('r', request()), row('o', result('executed')), row('a', 'Done', 'Message')];
    const { messages, outcomes } = extractConfirmationOutcomes(msgs);
    expect(messages.map((m) => m.key)).toEqual(['r', 'a']);
    expect(outcomes['CONF-1'].state).toBe('executed');
  });

  it('a decided card keeps its state after reload instead of expiring', () => {
    const { messages, outcomes } = extractConfirmationOutcomes([row('r', request()), row('o', result('denied'))]);
    expect(resolveConfirmations(messages, outcomes, {})['CONF-1'].state).toBe('denied');
  });

  it('live pending state yields to a decided outcome, live decided state wins', () => {
    const outcomes = { 'CONF-1': { id: 'CONF-1', state: 'executed' as const } };
    const live = { 'CONF-1': { id: 'CONF-1', state: 'pending' } } as never;
    expect(resolveConfirmations([], outcomes, live)['CONF-1'].state).toBe('executed');
    const failed = { 'CONF-1': { id: 'CONF-1', state: 'failed' } } as never;
    expect(resolveConfirmations([], outcomes, failed)['CONF-1'].state).toBe('failed');
  });

  it('reports the approval state of a tool result', () => {
    expect(approvalStateOf(request(), {})).toBe('pending');
    expect(approvalStateOf('plain', {})).toBeNull();
    expect(approvalStateOf(request(), { 'CONF-1': { state: 'denied' } } as never)).toBe('denied');
  });
});
