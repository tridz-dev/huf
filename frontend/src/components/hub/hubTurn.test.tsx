// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { ChatMessage } from '@/services/chatApi';
import type { HubReadiness } from '@/services/hubApi';
import { describeSendFailure, hubMessagesFromRows, NOT_CONFIGURED_MESSAGE, toolResultsOfLastTurn } from './hubTurn';
import { HubConversationView } from './HubConversationView';

vi.mock('sonner', () => ({ toast: { info: vi.fn(), success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/frappe-sdk', () => ({ call: { post: vi.fn(), get: vi.fn() }, db: { getDocList: vi.fn().mockResolvedValue([]) }, auth: {}, frappe: {} }));
vi.mock('@/contexts/UserContext', () => ({ useUser: () => ({ user: { full_name: 'Test User' } }) }));
afterEach(cleanup);

const row = (id: string, kind: string, isAgent: boolean, content: string): ChatMessage => ({ id, conversation: 'C', kind, isAgent, content });
const diffText = 'Requesting Tool: preview_flow_publish\n\n**Tool Result:**\n' + JSON.stringify({ render: { kind: 'flow_diff', data: { flow_id: 'F1', diff: { added: [{ id: 'a', type: 't' }], edges: {} } } } });

const readiness = (present: boolean): HubReadiness => ({
	orchestrator: { present, disabled: false, provider_configured: true },
	providers_with_keys: 1, models_available: 1, ready: present, remediation: [],
});

describe('toolResultsOfLastTurn', () => {
	it('returns only tool results after the latest user message', () => {
		const rows = [
			row('1', 'Message', false, 'first'), row('2', 'Tool Result', false, 'old'), row('3', 'Message', true, 'ok'),
			row('4', 'Message', false, 'second'), row('5', 'Tool Call', true, 'call'), row('6', 'Tool Result', false, 'new1'), row('7', 'Tool Result', false, 'new2'),
		];
		expect(toolResultsOfLastTurn(rows)).toEqual(['new1', 'new2']);
	});
});

describe('hubMessagesFromRows', () => {
	it('folds tool results into the following assistant message and hides tool calls', () => {
		const msgs = hubMessagesFromRows([
			row('1', 'Message', false, 'build it'), row('2', 'Tool Call', true, 'call'), row('3', 'Tool Result', false, 'r1'), row('4', 'Message', true, 'done'),
		]);
		expect(msgs).toHaveLength(2);
		expect(msgs[1]).toMatchObject({ role: 'assistant', content: 'done', toolResults: ['r1'] });
	});
	it('keeps trailing tool results as an assistant message of their own', () => {
		const msgs = hubMessagesFromRows([row('1', 'Message', false, 'x'), row('2', 'Tool Result', false, 'r1')]);
		expect(msgs[1]).toMatchObject({ role: 'assistant', content: '', toolResults: ['r1'] });
	});
});

describe('describeSendFailure', () => {
	it('names the real failure for provider or tool errors', () => {
		expect(describeSendFailure(new Error('Tool names must be unique'), readiness(true))).toContain('Tool names must be unique');
	});
	it('only claims the agent is missing when readiness says so', () => {
		expect(describeSendFailure(new Error('boom'), readiness(false))).toBe(NOT_CONFIGURED_MESSAGE);
		expect(describeSendFailure(new Error('boom'), null)).not.toBe(NOT_CONFIGURED_MESSAGE);
	});
	it('falls back to a pointer to Executions for an empty error', () => {
		expect(describeSendFailure({}, readiness(true))).toContain('Executions');
	});
});

describe('HubConversationView', () => {
	const props = {
		inputValue: '', setInputValue: () => {}, onSend: () => {}, showSlashMenu: false, slashQuery: '', onSlashSelect: () => {}, onNewChat: () => {},
	};
	it('renders flow cards from the tool results of an assistant message', () => {
		render(
			<MemoryRouter>
				<HubConversationView {...props} messages={[{ role: 'assistant', content: 'Here is the plan', toolResults: [diffText, '{"hits":1}'] }]} />
			</MemoryRouter>,
		);
		expect(screen.getByLabelText('Flow changes')).toBeTruthy();
		expect(screen.getByText('Here is the plan')).toBeTruthy();
	});
	it('shows the no-provider notice with token colours that do not put warning text on a warning fill', () => {
		const { container } = render(
			<MemoryRouter>
				<HubConversationView {...props} messages={[{ role: 'assistant', content: '__NO_PROVIDER__' }]} />
			</MemoryRouter>,
		);
		expect(screen.getByText('No AI Provider configured')).toBeTruthy();
		const box = container.querySelector('.border-warning') as HTMLElement;
		expect(box.className).toContain('bg-warning-tint');
		expect(box.className).not.toMatch(/(^|\s)bg-warning(\s|$)/);
		box.querySelectorAll('p:not(:first-child), li').forEach((el) => expect(el.className).not.toContain('text-warning'));
	});
});
