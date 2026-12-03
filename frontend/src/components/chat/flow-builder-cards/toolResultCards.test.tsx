// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { parseFlowRenderEnvelope, renderFlowBuilderResult, renderToolResultCard, toolResultText, peelToolResult } from './index';
import { ChatMessage } from '../ChatMessage';
import type { MessageType } from '../types';

vi.mock('sonner', () => ({ toast: { info: vi.fn(), success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/frappe-sdk', () => ({
	call: { post: vi.fn(), get: vi.fn() },
	db: { getDoc: vi.fn().mockResolvedValue({}), getDocList: vi.fn().mockResolvedValue([]) },
	auth: {},
	frappe: {},
}));
afterEach(cleanup);

const diff = {
	flow_id: 'F1',
	diff: { identical: false, added: [{ id: 'hook', type: 'trigger.webhook' }], removed: [], changed: [], edges: { added: [{ from: 'hook', to: 'notify' }], removed: [] } },
};
const diffResult = { ok: true, render: { kind: 'flow_diff', data: diff } };
const validationResult = { ok: true, render: { kind: 'flow_validation', data: { ok: true, errors: [], issues: [], flow_id: 'F1' } } };
const approval = {
	type: 'confirmation_request', id: 'ATC-1', tool: 'publish_flow_draft', state: 'pending',
	summary: { title: 'Publish flow' }, expires_at: '2099-01-01T00:00:00Z',
};

const socketWrapped = (o: unknown) => JSON.stringify({ output: JSON.stringify(o) });
const persisted = (o: unknown) => `Requesting Tool: preview_flow_publish\nArguments: {"flow_id": "F1"}\n\n**Tool Result:**\n${JSON.stringify(o)}`;

describe('tool result shapes', () => {
	it.each([
		['object', diffResult],
		['json string', JSON.stringify(diffResult)],
		['socket output wrapper', socketWrapped(diffResult)],
		['wrapper object', { output: JSON.stringify(diffResult) }],
		['persisted message text', persisted(diffResult)],
	])('finds the render envelope in a %s', (_name, raw) => {
		expect(parseFlowRenderEnvelope(raw)?.kind).toBe('flow_diff');
	});
	it('ignores results without an envelope', () => {
		expect(parseFlowRenderEnvelope(persisted({ ok: true }))).toBeNull();
		expect(parseFlowRenderEnvelope(socketWrapped({ ok: true }))).toBeNull();
		expect(peelToolResult('plain text')).toBe('plain text');
		expect(toolResultText(null)).toBeNull();
	});
});

describe('renderToolResultCard', () => {
	it('shows the approval card for a bare approval request in any shape', () => {
		for (const raw of [JSON.stringify(approval), socketWrapped(approval), persisted(approval)]) {
			const { unmount } = render(<MemoryRouter>{renderToolResultCard(raw)}</MemoryRouter>);
			expect(screen.getByRole('button', { name: 'Approve' })).toBeTruthy();
			unmount();
		}
	});
	it('returns null for ordinary results', () => {
		expect(renderToolResultCard('{"hits": 3}')).toBeNull();
		expect(renderFlowBuilderResult('{"hits": 3}')).toBeNull();
	});
});

describe('ChatMessage persisted run group', () => {
	it('renders the diff, validation and approval cards of one grouped Tool Result message', () => {
		const rows = [persisted(validationResult), persisted(diffResult), persisted(approval)];
		const message: MessageType = {
			key: 'grp', from: 'assistant', kind: 'Tool Result', versions: [{ id: 'g1', content: rows[0] }],
			tools: rows.map((r, i) => ({ tool_call_id: `t${i}`, name: 'x', description: 'x', status: 'output-available' as const, parameters: {}, result: r, error: undefined })),
		};
		render(
			<MemoryRouter>
				<ChatMessage message={message} status="ready" onFeedback={() => {}} scrollToBottomAfterPaint={() => {}} />
			</MemoryRouter>,
		);
		expect(screen.getByLabelText('Flow validation')).toBeTruthy();
		expect(screen.getByLabelText('Flow changes')).toBeTruthy();
		expect(screen.getByRole('button', { name: 'Approve' })).toBeTruthy();
	});
});

describe('ChatMessage with several tool calls', () => {
	const tool = (id: string, name: string, result: unknown) => ({
		tool_call_id: id, name, description: name, status: 'output-available' as const, parameters: {}, result: typeof result === 'string' ? result : JSON.stringify(result), error: undefined,
	});
	const message: MessageType = {
		key: 'run-1', from: 'assistant', runStatus: 'Success', versions: [{ id: 'v1', content: 'Draft is ready.' }],
		tools: [
			tool('c1', 'list_flow_node_types', { ok: true, items: [] }),
			tool('c2', 'preview_flow_publish', socketWrapped(diffResult)),
			tool('c3', 'validate_flow_draft', validationResult),
		],
	};
	it('renders the diff and validation cards even though the tools are collapsed and not first', () => {
		render(
			<MemoryRouter>
				<ChatMessage message={message} status="ready" onFeedback={() => {}} scrollToBottomAfterPaint={() => {}} />
			</MemoryRouter>,
		);
		expect(screen.getByLabelText('Flow changes')).toBeTruthy();
		expect(screen.getByLabelText('Flow validation')).toBeTruthy();
	});
	it('renders a persisted Tool Result row that carries a card in its text', () => {
		render(
			<MemoryRouter>
				<ChatMessage
					message={{ key: 'm2', from: 'assistant', kind: 'Tool Result', versions: [{ id: 'v2', content: persisted(diffResult) }] }}
					status="ready" onFeedback={() => {}} scrollToBottomAfterPaint={() => {}}
				/>
			</MemoryRouter>,
		);
		expect(screen.getByLabelText('Flow changes')).toBeTruthy();
	});
});
