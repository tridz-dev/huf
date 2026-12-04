// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { useRef, useState } from 'react';
import type { ToolCallEvent } from '@/hooks/useChatSocket';
import type { ToolConfirmation } from '@/services/toolConfirmation/toolConfirmationApi';
import { liveToolResult, mergeToolResults } from './hubLive';
import { dedupeCardResults } from './hubCardResults';
import { watchApprovalOutcome } from './hubApprovals';
import { useHubLiveToolResults } from './useHubLiveToolResults';
import { useHubApprovals } from './useHubApprovals';
import { HubConversationView } from './HubConversationView';
import type { HubMessage } from './hubTurn';

const handlers: Record<string, (e: unknown) => void> = {};
vi.mock('@/contexts/SocketContext', () => ({
	useSocket: () => ({ on: (n: string, h: (e: unknown) => void) => { handlers[n] = h; }, off: (n: string) => { delete handlers[n]; } }),
}));
vi.mock('sonner', () => ({ toast: { info: vi.fn(), success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/frappe-sdk', () => ({ call: { post: vi.fn(), get: vi.fn() }, db: { getDocList: vi.fn().mockResolvedValue([]) }, auth: {}, frappe: {} }));
vi.mock('@/contexts/UserContext', () => ({ useUser: () => ({ user: { full_name: 'Test User' } }) }));
afterEach(() => { cleanup(); for (const k of Object.keys(handlers)) delete handlers[k]; });

const ORIGINAL = "Original still runs: every day at 9:00 AM. This is an unpublished draft copy of 'Daily'.";
const problem = { node_id: 'end', code: 'SCHEMA', message: 'End: Value is required.', fix: 'Set the End step value.' };
const fork = { user_message: ORIGINAL, ok: true, flow_id: 'F2', flow_name: 'Daily (copy)', forked_from: 'F1', status: 'Draft', is_draft_copy: true, original_flow_id: 'F1' };
const update = { ...fork, applied: true, saved: true, version: 2, validation_problems: [problem], publishable: false };
const diff = { ok: true, render: { kind: 'flow_diff', data: { flow_id: 'F2', diff: { identical: false, added: [{ id: 'end', type: 'output' }], removed: [], changed: [], edges: { added: [], removed: [] } } } } };
const validation = { ok: true, render: { kind: 'flow_validation', data: { ok: false, errors: [], issues: [{ node_id: 'end', message: 'End: Value is required.' }], flow_id: 'F2' } } };
const request = { type: 'confirmation_request', id: 'ATC-1', tool: 'publish_flow_draft', state: 'pending', summary: { action: "Publish flow 'Daily'" }, expires_at: '2099-01-01T00:00:00Z' };

// The streaming path sends a string result as {output: "<json>"}; the object path sends the dict itself.
const wrapped = (id: string, result: unknown): ToolCallEvent & { result: string } => ({
	type: 'tool_call_completed', agent_run_id: 'RUN', conversation_id: 'C1', message_id: 'M', tool_call_id: id, tool_name: 'x', tool_status: 'Completed',
	tool_result: { output: JSON.stringify(result) }, result: JSON.stringify(result).slice(0, 1000),
});
const plain = (id: string, result: unknown): ToolCallEvent => ({ ...wrapped(id, result), tool_result: result as Record<string, unknown> });
const persisted = (o: unknown) => `Requesting Tool: x\n\n**Tool Result:**\n${JSON.stringify(o)}`;

describe('live cards from the {output} wrapper (diff, validation, draft)', () => {
	it('keeps results whose JSON sits inside the wrapper string', () => {
		for (const result of [diff, validation, fork, update]) expect(liveToolResult(wrapped('1', result))).not.toBeNull();
	});
	it('hands the card parser the unwrapped result', () => {
		expect(JSON.parse(liveToolResult(wrapped('1', diff)) as string).render.kind).toBe('flow_diff');
	});
});

describe('one card per thing', () => {
	it('fork and update of the same copy are one draft card (the update, with its unfinished list)', () => {
		const out = dedupeCardResults([JSON.stringify(fork), JSON.stringify(update)]);
		expect(out).toHaveLength(1);
		expect(out[0]).toContain('validation_problems');
	});
	it('a live result and the same result saved later are one card', () => {
		const live = [liveToolResult(wrapped('1', diff)) as string];
		expect(mergeToolResults(live, [persisted(diff)])).toHaveLength(1);
	});
	it('a saved list with extra non-card rows never drops a live card', () => {
		const live = [liveToolResult(wrapped('1', validation)) as string, liveToolResult(wrapped('2', diff)) as string];
		const merged = mergeToolResults(live, [persisted({ hits: 3 }), persisted({ flows: [] }), persisted({ flows: [1] }), persisted(validation)]);
		expect(merged.some((r) => r.includes('flow_diff'))).toBe(true);
	});
});

function Harness({ reload = async () => {} }: { reload?: (id: string) => Promise<void> }) {
	const [messages, setMessages] = useState<HubMessage[]>([{ role: 'assistant', content: '', _key: 'live' }]);
	const [confirmations, setConfirmations] = useState<Record<string, ToolConfirmation>>({});
	const key = useRef<string | null>('live');
	const approvals = useHubApprovals({ conversationId: 'C1', setConfirmations, fetchContents: async () => [], reload });
	useHubLiveToolResults('C1', key, setMessages, approvals.onApproval);
	return (
		<MemoryRouter>
			<HubConversationView messages={messages} inputValue="" setInputValue={() => {}} onSend={() => {}} showSlashMenu={false} slashQuery="" onSlashSelect={() => {}} onNewChat={() => {}}
				confirmations={confirmations} onConfirmationUpdated={(c) => setConfirmations((p) => ({ ...p, [c.id]: c }))} onConfirmationDecided={(c) => { void approvals.onDecided(c); }} />
		</MemoryRouter>
	);
}
const send = (e: unknown) => act(() => handlers['conversation:C1'](e));

describe('Hub home live run of a draft copy', () => {
	it('shows one draft-copy card, plus the diff and validation cards, from live events', () => {
		render(<Harness />);
		send(wrapped('t1', fork));
		send(wrapped('t2', update));
		send(wrapped('t3', diff));
		send(wrapped('t4', validation));
		expect(screen.getAllByLabelText('Flow draft')).toHaveLength(1);
		expect(screen.getByLabelText('Flow changes')).toBeTruthy();
		expect(screen.getByLabelText('Flow validation')).toBeTruthy();
	});
	it('also with plain object results', () => {
		render(<Harness />);
		send(plain('t1', fork));
		send(plain('t2', update));
		expect(screen.getAllByLabelText('Flow draft')).toHaveLength(1);
	});
});

describe('Hub home approval card resolves live', () => {
	const serialized = (state: string) => ({ ...request, state, conversation: 'C1' });
	it('goes from Sending to the resolved state on the approval-resolved event and refreshes saved messages', async () => {
		const reload = vi.fn().mockResolvedValue(undefined);
		render(<Harness reload={reload} />);
		send(plain('t1', request));
		send({ type: 'approval-requested', conversation_id: 'C1', confirmation: serialized('pending') });
		expect(screen.getByRole('button', { name: 'Approve' })).toBeTruthy();
		send({ type: 'approval-resolved', conversation_id: 'C1', confirmation: serialized('approved') });
		expect(screen.getByTestId('confirmation-state').textContent).toBe('Sending…');
		send({ type: 'approval-resolved', conversation_id: 'C1', confirmation: serialized('executed') });
		expect(screen.getByTestId('confirmation-state').textContent).toBe('Approved and sent');
		expect(reload).toHaveBeenCalledWith('C1');
	});
	it('shows the failed state too, and ignores another conversation', () => {
		render(<Harness />);
		send(plain('t1', request));
		send({ type: 'approval-resolved', conversation_id: 'OTHER', confirmation: serialized('executed') });
		expect(screen.getByRole('button', { name: 'Approve' })).toBeTruthy();
		send({ type: 'approval-resolved', conversation_id: 'C1', confirmation: serialized('failed') });
		expect(screen.getByTestId('confirmation-state').textContent).toBe('Approved but failed to run');
	});
});

describe('watchApprovalOutcome (fallback when the socket event is missed)', () => {
	const result = (state: string) => JSON.stringify({ type: 'confirmation_result', id: 'ATC-1', state, result: { ok: true } });
	it('returns the recorded outcome once it is saved', async () => {
		let n = 0;
		const done = await watchApprovalOutcome({ id: 'ATC-1', sleep: async () => {}, isSettled: () => false, fetchContents: async () => (++n < 3 ? [] : [result('executed')]) });
		expect(done?.state).toBe('executed');
		expect(n).toBe(3);
	});
	it('stops when a socket event already settled the card, and gives up after the tries', async () => {
		expect(await watchApprovalOutcome({ id: 'ATC-1', sleep: async () => {}, isSettled: () => true, fetchContents: async () => [result('executed')] })).toBeNull();
		expect(await watchApprovalOutcome({ id: 'ATC-1', tries: 2, sleep: async () => {}, isSettled: () => false, fetchContents: async () => [] })).toBeNull();
	});
});

describe('saved outcome rows', () => {
	it('an assistant row holding only a recorded approval outcome shows no empty bubble', () => {
		const outcome = JSON.stringify({ type: 'confirmation_result', id: 'ATC-1', state: 'executed', result: {} });
		render(
			<MemoryRouter>
				<HubConversationView messages={[{ role: 'assistant', content: '', _key: 'a', toolResults: [outcome] }]} inputValue="" setInputValue={() => {}} onSend={() => {}} showSlashMenu={false} slashQuery="" onSlashSelect={() => {}} onNewChat={() => {}} />
			</MemoryRouter>,
		);
		expect(screen.queryByText('Hub Orchestrator')).toBeNull();
	});
});
