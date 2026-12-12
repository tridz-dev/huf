// @vitest-environment node
// Real pipeline: persisted rows -> mergeConversationItemsIntoMessages -> the
// actual ChatMessage component, rendered to HTML.
import { describe, expect, it, vi } from 'vitest';
import { renderToString } from 'react-dom/server';
import { createElement } from 'react';
import { StaticRouter } from 'react-router-dom';

vi.hoisted(() => {
	// ChatMessage reads window.location at import time; node has no window.
	(globalThis as Record<string, unknown>).window ??= { location: { origin: 'http://localhost' } };
});
vi.mock('sonner', () => ({ toast: { info: vi.fn(), success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/frappe-sdk', () => ({
	call: { post: vi.fn(), get: vi.fn() },
	db: { getDoc: vi.fn(), getDocList: vi.fn().mockResolvedValue([]) },
	auth: { getLoggedInUser: vi.fn() },
	frappe: {},
}));

import { ChatMessage } from './ChatMessage';
import { mergeConversationItemsIntoMessages, upsertToolUpdateFromSocket } from './chatMessageList.mappers';
import type { MessageType } from './types';
import type { ChatMessage as Item } from '@/services/chatApi';

const noop = () => {};
function render(message: MessageType): string {
	return renderToString(
		createElement(
			StaticRouter,
			{ location: '/' },
			createElement(ChatMessage, { message, status: 'ready', onFeedback: noop, scrollToBottomAfterPaint: noop }),
		),
	);
}
const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const count = (hay: string, needle: string) => hay.split(needle).length - 1;

const call = (over: Partial<Item> = {}): Item => ({
	id: 'AM-call',
	conversation: 'C1',
	content: 'Requesting Tool: test_deterministic_add\nArguments: {"numbers": [2, 3, 4]}',
	isAgent: true,
	kind: 'Tool Call',
	agentRun: 'AR-1',
	toolName: 'test_deterministic_add',
	toolStatus: 'Started',
	toolArgs: '{"numbers":[2,3,4]}',
	...over,
});

describe('U-11 persisted pending Tool Call renders the running state', () => {
	it('shows the tool row, not the raw request narrative', () => {
		const [msg] = mergeConversationItemsIntoMessages([], [call()]);
		expect(msg.tools?.[0].status).toBe('input-available');
		const out = text(render(msg));
		expect(out).not.toContain('Requesting Tool');
		expect(out).toContain('test_deterministic_add');
		expect(out.toLowerCase()).toMatch(/running/);
	});
	it('drops the call row once its Tool Result exists', () => {
		const result = call({
			id: 'AM-res',
			kind: 'Tool Result',
			toolStatus: 'Completed',
			content: 'Requesting Tool: test_deterministic_add\n\n**Tool Result:**\n{"sum": 9}',
		});
		const msgs = mergeConversationItemsIntoMessages([], [call(), result]);
		expect(msgs).toHaveLength(1);
		expect(msgs[0].tools?.[0].status).toBe('output-available');
	});
});

describe('N3 live tool call keeps its arguments', () => {
	it('completed event without tool_args does not wipe started args', () => {
		let msgs: MessageType[] = [];
		msgs = upsertToolUpdateFromSocket(msgs, {
			type: 'tool_call_started', agent_run_id: 'AR-1', conversation_id: 'C1', tool_call_id: 't1',
			tool_name: 'test_deterministic_add', tool_status: 'Started', tool_args: { numbers: [2, 3, 4] },
		} as never);
		msgs = upsertToolUpdateFromSocket(msgs, {
			type: 'tool_call_completed', agent_run_id: 'AR-1', conversation_id: 'C1', tool_call_id: 't1',
			tool_name: 'test_deterministic_add', tool_status: 'Completed', tool_result: { sum: 9 },
		} as never);
		expect(msgs[0].tools?.[0].parameters).toEqual({ numbers: [2, 3, 4] });
	});
	it('history merge fills empty live arguments from the stored tool call', () => {
		const live: MessageType = {
			key: 'AM-res', from: 'assistant', kind: 'Tool Result', agentRunId: 'AR-1',
			versions: [{ id: 'AM-res', content: '' }],
			tools: [{ tool_call_id: 't1', name: 'test_deterministic_add', description: 'x', status: 'output-available', parameters: {}, result: '9', error: undefined }],
		};
		const stored = call({ id: 'AM-res', kind: 'Tool Result', toolStatus: 'Completed', content: '**Tool Result:**\n9' });
		const [msg] = mergeConversationItemsIntoMessages([live], [stored]);
		expect(msg.tools?.[0].parameters).toEqual({ numbers: [2, 3, 4] });
	});
});

describe('N1 final answer after an approval decision renders once', () => {
	it('live run message and persisted answer do not both show the answer', () => {
		const live: MessageType = {
			key: 'AR-1', from: 'assistant', agentRunId: 'AR-1',
			versions: [{ id: 'AR-1', content: 'The total is 9.' }],
			tools: [{ tool_call_id: 't1', name: 'test_deterministic_add', description: 'x', status: 'output-available', parameters: { numbers: [2, 3] }, result: '9', error: undefined }],
		};
		const items: Item[] = [
			call({ id: 'AM-res', kind: 'Tool Result', toolStatus: 'Completed', content: '**Tool Result:**\n9' }),
			{ id: 'AM-ans', conversation: 'C1', content: 'The total is 9.', isAgent: true, kind: 'Message', agentRun: 'AR-1' },
		];
		const msgs = mergeConversationItemsIntoMessages([live], items);
		// ChatMessage renders markdown through streamdown, which paints in an
		// effect, so count the answer on the message list that ChatMessage maps over.
		const withAnswer = msgs.filter((m) => m.versions.some((v) => v.content.includes('The total is 9.')));
		expect(withAnswer).toHaveLength(1);
		const html = text(msgs.map(render).join('\n'));
		expect(count(html, 'test_deterministic_add')).toBeGreaterThanOrEqual(1);
		expect(msgs.filter((m) => m.tools?.some((t) => t.name === 'test_deterministic_add'))).toHaveLength(1);
	});
});
