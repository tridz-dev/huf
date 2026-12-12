// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { ChatMessage } from '../ChatMessage';
import { renderToolResultCard } from '../flow-builder-cards';
import type { MessageType } from '../types';
import { HubConversationView } from '../../hub/HubConversationView';
import { renderHook } from '@testing-library/react';
import { collectResolutions, parseConfirmationResult, useConfirmationResolutions } from './confirmationResult';

vi.mock('sonner', () => ({ toast: { info: vi.fn(), success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/frappe-sdk', () => ({
	call: { post: vi.fn(), get: vi.fn() },
	db: { getDoc: vi.fn().mockResolvedValue({}), getDocList: vi.fn().mockResolvedValue([]) },
	auth: {},
	frappe: {},
}));
vi.mock('@/contexts/UserContext', () => ({ useUser: () => ({ user: { full_name: 'Test User' } }) }));
afterEach(cleanup);

const request = {
	type: 'confirmation_request', id: 'ATC-1', tool: 'publish_flow_draft', state: 'pending',
	summary: { action: 'Publish flow' }, expires_at: '2099-01-01T00:00:00Z',
};
const result = (state: string, extra: Record<string, unknown> = {}) => ({
	type: 'confirmation_result', id: 'ATC-1', tool: 'publish_flow_draft', state,
	result: null, message: 'Model-facing note. Do not run it again.', ...extra,
});
const persisted = (o: unknown) => `Requesting Tool: publish_flow_draft\n\n**Tool Result:**\n${JSON.stringify(o)}`;
const wrapped = (o: unknown) => JSON.stringify({ output: JSON.stringify(o) });

describe('parseConfirmationResult', () => {
	it.each([
		['raw json', JSON.stringify(result('executed'))],
		['socket wrapper', wrapped(result('executed'))],
		['persisted text', persisted(result('executed'))],
	])('reads a %s', (_n, raw) => {
		expect(parseConfirmationResult(raw)).toMatchObject({ id: 'ATC-1', state: 'executed' });
	});
	it('ignores requests, plain text and unknown states', () => {
		expect(parseConfirmationResult(JSON.stringify(request))).toBeNull();
		expect(parseConfirmationResult('hello')).toBeNull();
		expect(parseConfirmationResult(JSON.stringify(result('weird')))).toBeNull();
		expect(collectResolutions([null, undefined, 'x'])).toEqual({});
	});
});

describe.each([
	['executed', 'Approved and sent', {}],
	['denied', 'Denied', {}],
	['expired', 'Expired', {}],
	['failed', 'Approved but failed to run', { result: { error: 'Boom: flow invalid' } }],
])('reloaded approval card, outcome %s', (state, label, extra) => {
	const resolutions = collectResolutions([JSON.stringify(result(state, extra))]);

	it('renders resolved: label, no buttons, no countdown', () => {
		render(<MemoryRouter>{renderToolResultCard(persisted(request), { resolutions })}</MemoryRouter>);
		expect(screen.getByTestId('tool-confirmation-card').getAttribute('data-state')).toBe(state);
		expect(screen.getByTestId('confirmation-state').textContent).toBe(label);
		expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
		expect(screen.queryByRole('button', { name: 'Deny' })).toBeNull();
		expect(screen.queryByTestId('confirmation-countdown')).toBeNull();
		if (state === 'failed') expect(screen.getByTestId('confirmation-outcome').textContent).toBe('Boom: flow invalid');
	});

	it('hides the raw result row and resolves the request row in ChatMessage', () => {
		const resultMsg: MessageType = { key: 'r', from: 'assistant', kind: 'Tool Result', versions: [{ id: 'r', content: JSON.stringify(result(state, extra)) }] };
		const view = render(
			<MemoryRouter>
				<ChatMessage message={resultMsg} status="ready" onFeedback={() => {}} scrollToBottomAfterPaint={() => {}} />
			</MemoryRouter>,
		);
		expect(view.container.textContent).toBe('');
		view.unmount();
		const requestMsg: MessageType = { key: 'q', from: 'assistant', kind: 'Tool Result', versions: [{ id: 'q', content: persisted(request) }] };
		render(
			<MemoryRouter>
				<ChatMessage message={requestMsg} status="ready" confirmationResolutions={resolutions} onFeedback={() => {}} scrollToBottomAfterPaint={() => {}} />
			</MemoryRouter>,
		);
		expect(screen.getByTestId('confirmation-state').textContent).toBe(label);
		expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
		expect(screen.queryByText(/confirmation_result/)).toBeNull();
	});
});

describe('pending approval', () => {
	it('keeps live buttons and the countdown when no outcome is recorded', () => {
		render(<MemoryRouter>{renderToolResultCard(persisted(request), { resolutions: {} })}</MemoryRouter>);
		expect(screen.getByRole('button', { name: 'Approve' })).toBeTruthy();
		expect(screen.getByRole('button', { name: 'Deny' })).toBeTruthy();
		expect(screen.getByTestId('confirmation-countdown')).toBeTruthy();
	});
});

describe('Hub reload path', () => {
	it('folds the persisted result into the approval card and hides the raw JSON', () => {
		const messages = [
			{ role: 'assistant' as const, content: 'Ready to publish.', _key: 'a1', toolResults: [persisted(request), JSON.stringify(result('executed'))] },
			{ role: 'assistant' as const, content: JSON.stringify(result('executed')), _key: 'a2' },
		];
		const { container } = render(
			<MemoryRouter>
				<HubConversationView
					messages={messages} inputValue="" setInputValue={() => {}} onSend={() => {}}
					showSlashMenu={false} slashQuery="" onSlashSelect={() => {}} onNewChat={() => {}} onHome={() => {}}
				/>
			</MemoryRouter>,
		);
		expect(screen.getByTestId('confirmation-state').textContent).toBe('Approved and sent');
		expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
		expect(screen.queryByTestId('confirmation-countdown')).toBeNull();
		expect(container.textContent).not.toContain('confirmation_result');
	});
});

describe('useConfirmationResolutions', () => {
	it('attaches the follow-up row\'s own tool_call_id', () => {
		const msg = { key: 'AM-5', from: 'assistant', kind: 'Tool Result', toolCallId: 'call_1', versions: [{ id: 'AM-5', content: JSON.stringify(result('expired', { reason: 'cancelled' })) }] } as MessageType;
		const { result: r } = renderHook(() => useConfirmationResolutions([msg]));
		expect(r.current['ATC-1']).toMatchObject({ state: 'expired', reason: 'cancelled', toolCallId: 'call_1' });
	});
});
