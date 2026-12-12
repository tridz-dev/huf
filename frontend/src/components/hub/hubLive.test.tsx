// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { useRef, useState } from 'react';
import type { ToolCallEvent } from '@/hooks/useChatSocket';
import { liveToolResult, mergeToolResults } from './hubLive';
import { useHubLiveToolResults } from './useHubLiveToolResults';
import { HubConversationView } from './HubConversationView';
import { finishHubTurn, type HubMessage } from './hubTurn';

const handlers: Record<string, (e: unknown) => void> = {};
vi.mock('@/contexts/SocketContext', () => ({
	useSocket: () => ({ on: (n: string, h: (e: unknown) => void) => { handlers[n] = h; }, off: (n: string) => { delete handlers[n]; } }),
}));
vi.mock('sonner', () => ({ toast: { info: vi.fn(), success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/frappe-sdk', () => ({ call: { post: vi.fn(), get: vi.fn() }, db: { getDocList: vi.fn().mockResolvedValue([]) }, auth: {}, frappe: {} }));
vi.mock('@/contexts/UserContext', () => ({ useUser: () => ({ user: { full_name: 'Test User' } }) }));
afterEach(() => { cleanup(); for (const k of Object.keys(handlers)) delete handlers[k]; });

const diffResult = { ok: true, render: { kind: 'flow_diff', data: { flow_id: 'F1', diff: { identical: false, added: [{ id: 'hook', type: 'trigger.webhook' }], removed: [], changed: [], edges: { added: [], removed: [] } } } } };
const validationResult = { ok: true, render: { kind: 'flow_validation', data: { ok: true, errors: [], issues: [], flow_id: 'F1' } } };
const approval = { type: 'confirmation_request', id: 'ATC-1', tool: 'publish_flow_draft', state: 'pending', summary: { action: "Publish flow 'X'" }, expires_at: '2099-01-01T00:00:00Z' };

// Event shape published by `_publish_stream_tool_outcome` for a result that is a dict.
const completed = (id: string, result: unknown): ToolCallEvent & { result: string } => ({
	type: 'tool_call_completed', agent_run_id: 'RUN', conversation_id: 'C1', message_id: 'M', tool_call_id: id, tool_name: 'x',
	tool_status: 'Completed', tool_result: result as Record<string, unknown>, result: JSON.stringify(result),
});

describe('liveToolResult', () => {
	it('reads the object result of a completed event', () => {
		expect(JSON.parse(liveToolResult(completed('1', diffResult)) as string).render.kind).toBe('flow_diff');
	});
	it('reads the {output} wrapper used when the result was not an object', () => {
		const event = { ...completed('1', { output: JSON.stringify(approval) }) };
		expect(liveToolResult(event)).toContain('confirmation_request');
	});
	it('ignores started, failed and ordinary results', () => {
		expect(liveToolResult({ ...completed('1', diffResult), type: 'tool_call_started' })).toBeNull();
		expect(liveToolResult({ ...completed('1', diffResult), type: 'tool_call_failed' })).toBeNull();
		expect(liveToolResult(completed('1', { hits: 3 }))).toBeNull();
	});
	it('mergeToolResults never shows fewer results than already shown', () => {
		expect(mergeToolResults(['a', 'b'], ['a'])).toEqual(['a', 'b']);
		expect(mergeToolResults(['a'], ['a', 'b'])).toEqual(['a', 'b']);
		expect(mergeToolResults(undefined, ['a'])).toEqual(['a']);
	});
});

function Harness() {
	const [messages, setMessages] = useState<HubMessage[]>([{ role: 'assistant', content: '', _key: 'live' }]);
	const key = useRef<string | null>('live');
	useHubLiveToolResults('C1', key, setMessages);
	return (
		<MemoryRouter>
			<HubConversationView messages={messages} inputValue="" setInputValue={() => {}} onSend={() => {}} showSlashMenu={false} slashQuery="" onSlashSelect={() => {}} onNewChat={() => {}} />
		</MemoryRouter>
	);
}

describe('Hub home live cards', () => {
	it('renders validation, diff and approval cards as the socket events arrive', () => {
		render(<Harness />);
		const send = (e: unknown) => act(() => handlers['conversation:C1'](e));
		send(completed('t1', validationResult));
		expect(screen.getByLabelText('Flow validation')).toBeTruthy();
		send(completed('t2', diffResult));
		expect(screen.getByLabelText('Flow changes')).toBeTruthy();
		send(completed('t3', approval));
		expect(screen.getByRole('button', { name: 'Approve' })).toBeTruthy();
	});

	it('shows the same result once when the saved fetch later returns it again in persisted form', async () => {
		const persisted = (o: unknown) => `Requesting Tool: x\n\n**Tool Result:**\n${JSON.stringify(o)}`;
		const shown: string[][] = [];
		await finishHubTurn('RUN', {
			endStreaming: () => {},
			loadToolResults: async () => [persisted(validationResult), persisted(diffResult)],
			showToolResults: (r) => shown.push(r),
		});
		expect(shown[0]).toHaveLength(2);
	});
});
