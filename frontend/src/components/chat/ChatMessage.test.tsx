// @vitest-environment jsdom
//
// Component tests for ChatMessage (see the CURRENT_STATE audit (archived in the workspace) §6 for
// the behavioral contracts these pin down) plus a render-list duplicate-id
// test against ChatMessageList's rendering path. Follows the jsdom +
// Testing Library pattern established in components/ui/badge.test.tsx.
import { afterEach, describe, expect, it, vi, beforeEach } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { toast } from 'sonner';

import { ChatMessage } from './ChatMessage';
import type { MessageType } from './types';

// vitest.config.ts doesn't set `test.globals`, so Testing Library's
// auto-cleanup (which relies on a global `afterEach`) isn't wired up
// implicitly — clean up the DOM after every test explicitly instead,
// otherwise later tests in this file see leftover nodes from earlier ones.
afterEach(() => {
	cleanup();
});

vi.mock('sonner', () => ({
	toast: {
		info: vi.fn(),
		success: vi.fn(),
		error: vi.fn(),
	},
}));

// ChatMessage doesn't call any backend service directly for tool-call
// approve/deny (there is none — see the TODO(tool-call-approval-api) in
// ChatMessage.tsx), but it does route all real backend calls through
// `@/lib/frappe-sdk`'s `call`. Mock it so we can assert it is never invoked
// by the approve/deny buttons, and so the real FrappeApp client (which talks
// to `window.location.origin`) never gets constructed in this jsdom test.
//
// `db.getDocList` must resolve to an array (not the default `vi.fn()`
// undefined return): ChatMessage now also renders via
// `useProcedureRunLookup`/`useProcedureRunSummaries`
// (agentProcedureRunApi.ts's `getProcedureRunsForToolCalls`), added by the
// Agent Procedure feature merged in from `pre-develop`. That call does
// `for (const row of rows)` over the resolved value; an unmocked `undefined`
// throws "rows is not iterable" as an unhandled rejection, which crashes
// the render for any test with more than one ChatMessage instance mounted
// (the duplicate-id test below).
vi.mock('@/lib/frappe-sdk', () => ({
	call: { post: vi.fn(), get: vi.fn() },
	db: { getDoc: vi.fn().mockResolvedValue({}), getDocList: vi.fn().mockResolvedValue([]) },
	auth: { getLoggedInUser: vi.fn() },
	frappe: {},
}));

// `SubscriptionAuthCard` (rendered for `runStatus === 'Waiting Authentication'`)
// calls `beginSubscriptionAuth` on mount to fetch the challenge — mock it so
// the C3-wiring test below doesn't hit the real Frappe backend.
vi.mock('@/services/subscription/runtimeApi', () => ({
	beginSubscriptionAuth: vi.fn().mockResolvedValue({
		name: 'CHALLENGE-1',
		mode: 'device_code',
		verification_url: 'https://example.com/verify',
		user_code: 'ABCD-1234',
		safe_instructions: 'Open the link and enter the code.',
	}),
	pollSubscriptionAuth: vi.fn().mockResolvedValue({ state: 'pending' }),
	cancelSubscriptionAuth: vi.fn().mockResolvedValue(undefined),
	submitSubscriptionAuthInput: vi.fn().mockResolvedValue({ state: 'pending' }),
}));

const noop = () => {};

function baseMessage(overrides: Partial<MessageType> = {}): MessageType {
	return {
		key: 'msg-1',
		from: 'user',
		versions: [{ id: 'v-1', content: 'Hello there' }],
		...overrides,
	};
}

function renderMessage(message: MessageType, statusOverride: 'submitted' | 'streaming' | 'ready' | 'error' = 'ready') {
	return render(
		<MemoryRouter>
			<ChatMessage
				message={message}
				status={statusOverride}
				onFeedback={noop}
				scrollToBottomAfterPaint={noop}
			/>
		</MemoryRouter>
	);
}

describe('ChatMessage — basic rendering', () => {
	it('renders a user message with its text content', () => {
		renderMessage(baseMessage({ from: 'user', versions: [{ id: 'v-1', content: 'Hello there' }] }));

		expect(screen.getByText('Hello there')).toBeInTheDocument();
	});

	it('renders an assistant message with its text content', () => {
		renderMessage(
			baseMessage({
				key: 'msg-2',
				from: 'assistant',
				versions: [{ id: 'v-2', content: 'I can help with that.' }],
			})
		);

		expect(screen.getByText('I can help with that.')).toBeInTheDocument();
	});

	it('applies different structural classes for user vs assistant (role-based styling)', () => {
		const { container: userContainer } = renderMessage(
			baseMessage({ from: 'user', versions: [{ id: 'v-1', content: 'User text' }] })
		);
		expect(userContainer.querySelector('.is-user')).not.toBeNull();
		expect(userContainer.querySelector('.is-assistant')).toBeNull();

		const { container: assistantContainer } = renderMessage(
			baseMessage({ key: 'msg-3', from: 'assistant', versions: [{ id: 'v-3', content: 'Assistant text' }] })
		);
		expect(assistantContainer.querySelector('.is-assistant')).not.toBeNull();
		expect(assistantContainer.querySelector('.is-user')).toBeNull();
	});
});

describe('ChatMessage — tool-call rendering', () => {
	it('renders the tool name and arguments for a message with tool-call content', async () => {
		const user = userEvent.setup();
		const message = baseMessage({
			key: 'AR-0001',
			from: 'assistant',
			versions: [{ id: 'v-4', content: '' }],
			tools: [
				{
					tool_call_id: 'call-1',
					name: 'search_knowledge_base',
					description: 'search_knowledge_base',
					status: 'output-available',
					parameters: { query: 'refund policy' },
					result: '{"hits": 3}',
					error: undefined,
				},
			],
		});

		renderMessage(message);

		// Tool name is shown in the (single-tool) ToolHeader.
		expect(screen.getByText('search_knowledge_base')).toBeInTheDocument();

		// Arguments/output only mount once the collapsible row is expanded
		// (Radix Collapsible doesn't render ToolContent's children while
		// closed) — expand it via the same trigger a user would click.
		await user.click(screen.getByText('search_knowledge_base'));

		// Arguments render through the shared JsonViewer under a label, not as a one-line dump.
		expect(screen.getByText('Arguments')).toBeInTheDocument();
		await waitFor(() => expect(screen.getByText(/refund policy/)).toBeInTheDocument());
	});
});

describe('ChatMessage — live answer after tool calls', () => {
	const tool = {
		tool_call_id: 'call-1',
		name: 'knowledge_search_tool',
		description: 'knowledge_search_tool',
		status: 'output-available' as const,
		parameters: { query: 'refunds' },
		result: '{}',
		error: undefined,
	};

	it('shows the final answer under the tool row when a live run merged both into one message', () => {
		renderMessage(
			baseMessage({
				key: 'AR-0010',
				from: 'assistant',
				runStatus: 'Success',
				versions: [{ id: 'v-10', content: 'Refunds take 5 to 10 business days.' }],
				tools: [tool],
			})
		);
		expect(screen.getByText('Searched knowledge')).toBeInTheDocument();
		expect(screen.queryByText('knowledge_search_tool')).not.toBeInTheDocument();
		expect(screen.queryByText('Check for a procedure')).not.toBeInTheDocument();
		expect(screen.getByText(/Refunds take 5 to 10 business days/)).toBeInTheDocument();
	});

	it('moves the procedure check into the tool-group action menu', async () => {
		const user = userEvent.setup();
		const t2 = { ...tool, tool_call_id: 'tc-2', name: 'other_tool' };
		renderMessage(
			baseMessage({
				key: 'AR-0020',
				from: 'assistant',
				runStatus: 'Success',
				agentRunId: 'RUN-1',
				versions: [{ id: 'v-20', content: 'Done.' }],
				tools: [{ ...tool, tool_call_id: 'tc-1', name: 'first_tool' }, t2],
			} as never)
		);
		expect(screen.queryByText('Check for a procedure')).not.toBeInTheDocument();
		const trigger = screen.getByRole('button', { name: 'Tool call actions' });
		trigger.focus();
		await user.keyboard('{Enter}');
		expect(await screen.findByText('Check for a procedure')).toBeInTheDocument();
	});

	it('does not print the narrative of a persisted Tool Result row', () => {
		renderMessage(
			baseMessage({
				key: 'AR-0011',
				from: 'assistant',
				kind: 'Tool Result',
				versions: [{ id: 'v-11', content: 'Requesting Tool: knowledge_search_tool' }],
				tools: [tool],
			})
		);
		expect(screen.queryByText(/Requesting Tool/)).toBeNull();
	});
});

describe('ChatMessage: persisted decide tool result', () => {
	const trace = { decision_call: 'DC-1', policy: 'triage', outcome: 'answered', mode: 'enforce', answers: [{ value: 'refund' }] };
	const forms: Record<string, string> = {
		json: JSON.stringify({ decision_trace: trace }),
		narrative: `Requesting Tool: decide\n\n**Tool Result:**\n${JSON.stringify({ decision_trace: trace })}`,
	};
	for (const [label, content] of Object.entries(forms)) {
		it(`shows the trace chip, not a bare tool row, for the ${label} form`, () => {
			renderMessage(
				baseMessage({ key: `AR-d-${label}`, from: 'assistant', kind: 'Tool Result', versions: [{ id: `v-d-${label}`, content }], tools: [] })
			);
			expect(screen.getByText(/triage/)).toBeInTheDocument();
			expect(screen.queryByText(/Requesting Tool/)).toBeNull();
		});
	}
});

describe('ChatMessage — a pending-approval tool row has no inline approve/deny stub', () => {
	it('shows the needs-approval state without Allow/Deny buttons or a not-wired toast (the approval card owns the decision)', async () => {
		const { call } = await import('@/lib/frappe-sdk');

		const message = baseMessage({
			key: 'AR-0002',
			from: 'assistant',
			versions: [{ id: 'v-5', content: '' }],
			tools: [
				{
					tool_call_id: 'call-2',
					name: 'delete_customer_record',
					description: 'delete_customer_record',
					status: 'approval-requested',
					parameters: { id: 'CUST-1' },
					result: undefined,
					error: undefined,
				},
			],
		});

		renderMessage(message);

		expect(screen.getByText('needs approval')).toBeInTheDocument();
		expect(screen.queryByRole('button', { name: 'Allow' })).not.toBeInTheDocument();
		expect(screen.queryByRole('button', { name: 'Deny' })).not.toBeInTheDocument();
		expect(toast.info).not.toHaveBeenCalled();
		expect(call.post).not.toHaveBeenCalled();
		expect(call.get).not.toHaveBeenCalled();
	});
});

describe('ChatMessage — lifecycle run-status states render distinguishably', () => {
	beforeEach(() => {
		vi.clearAllMocks();
	});

	// Read from ChatMessage.tsx: `showLoading` renders MessageLoadingState for
	// Queued/Started; Success has no runStatus and shows the plain content;
	// Failed renders ChatErrorCard via `message.error`. There is no dedicated
	// "status badge" sub-component — the state is expressed through which of
	// these three branches renders, so we assert on that observable split.
	// MessageLoadingState (loading-messages.json) cycles through several
	// randomized copy strings, so we can't assert on exact text — the stable
	// signal is the BrainCircuit icon it renders (`lucide-brain-circuit`),
	// distinct from the ChatErrorCard/content branches below.
	it('Queued renders the loading state (BrainCircuit icon), not the final content', () => {
		const { container } = renderMessage(
			baseMessage({
				key: 'AR-Q',
				from: 'assistant',
				runStatus: 'Queued',
				versions: [{ id: 'v-q', content: '' }],
			}),
			'submitted'
		);

		expect(container.querySelector('.lucide-brain-circuit')).not.toBeNull();
	});

	it('Started renders the loading state as well (indistinguishable from Queued in the UI)', () => {
		const { container } = renderMessage(
			baseMessage({
				key: 'AR-S',
				from: 'assistant',
				runStatus: 'Started',
				versions: [{ id: 'v-s', content: '' }],
			}),
			'submitted'
		);

		expect(container.querySelector('.lucide-brain-circuit')).not.toBeNull();
	});

	it('Success (no runStatus, has content) renders the final message content, not the loading state', () => {
		const { container } = renderMessage(
			baseMessage({
				key: 'AR-OK',
				from: 'assistant',
				runStatus: undefined,
				versions: [{ id: 'v-ok', content: 'All done.' }],
			}),
			'ready'
		);

		expect(screen.getByText('All done.')).toBeInTheDocument();
		expect(container.querySelector('.lucide-brain-circuit')).toBeNull();
	});

	it('Failed renders the error card instead of content or loading state', () => {
		const { container } = renderMessage(
			baseMessage({
				key: 'AR-FAIL',
				from: 'assistant',
				runStatus: 'Failed',
				error: 'The run timed out.',
				versions: [{ id: 'v-fail', content: '' }],
			}),
			'error'
		);

		expect(screen.getByText('The run timed out.')).toBeInTheDocument();
		expect(container.querySelector('.lucide-brain-circuit')).toBeNull();
	});

	// C3 fix (fix-c3-frontend-auth-card-wiring): a parked run must render
	// SubscriptionAuthCard, not silently fall through to the timeout/error
	// treatment. This is only possible when `message.runtimeName` actually
	// gets set by the socket-event mapper (chatMessageList.mappers.ts) — with
	// runtimeName missing, SubscriptionAuthCard's own effect bails out before
	// ever calling `beginSubscriptionAuth`, and the card renders only its
	// static "Authentication required" heading, never the challenge details.
	it('Waiting Authentication with a populated runtimeName renders SubscriptionAuthCard (not the error card)', async () => {
		renderMessage(
			baseMessage({
				key: 'AR-AUTH',
				from: 'assistant',
				runStatus: 'Waiting Authentication',
				runtimeName: 'Claude Code (local)',
				versions: [{ id: 'v-auth', content: '' }],
			}),
			'ready'
		);

		// Static heading rendered regardless of whether the challenge has
		// loaded yet.
		expect(
			screen.getByText('Authentication required to continue this conversation.')
		).toBeInTheDocument();

		// Proves SubscriptionAuthCard did NOT bail out on a falsy
		// runtimeName: it only reaches this content after `beginSubscriptionAuth`
		// resolves, which its effect only calls when `runtimeName` is truthy.
		expect(await screen.findByText('ABCD-1234')).toBeInTheDocument();
		expect(screen.getByRole('link', { name: /Open sign-in page/i })).toHaveAttribute(
			'href',
			'https://example.com/verify'
		);

		// Never the red ChatErrorCard/timeout treatment for this state.
		expect(screen.queryByText(/No response from agent/i)).toBeNull();
	});
});

describe('ChatMessage list rendering — duplicate message ids are NOT deduplicated', () => {
	// This documents actual current behavior (per the CURRENT_STATE audit (archived in the workspace)
	// §6): nothing in the render path keys/dedupes by id before mapping to
	// JSX. If a hypothetical persistence bug produced two Agent Messages with
	// the same id in the messages array, React would render two separate DOM
	// nodes (with a duplicate-key console warning), not merge them into one.
	it('renders two DOM nodes when the same message id appears twice in the list', () => {
		const duplicated: MessageType = baseMessage({
			key: 'DUP-1',
			from: 'assistant',
			versions: [{ id: 'DUP-1', content: 'Duplicate content' }],
		});

		render(
			<MemoryRouter>
				{[duplicated, { ...duplicated }].map((message) => (
					// React key intentionally NOT unique here (both are
					// `message.key`), mirroring how ChatMessageList keys its
					// `.map()` — see ChatMessageList.tsx `key={message.key}`.
					// eslint-disable-next-line react/no-array-index-key
					<ChatMessage
						key={message.key}
						message={message}
						status="ready"
						onFeedback={noop}
						scrollToBottomAfterPaint={noop}
					/>
				))}
			</MemoryRouter>
		);

		expect(screen.getAllByText('Duplicate content')).toHaveLength(2);
	});
});

describe('ChatMessage — tools and final answer render together (B-05)', () => {
	const tool = {
		tool_call_id: 'call-b05',
		name: 'search_knowledge_base',
		description: 'search_knowledge_base',
		status: 'output-available' as const,
		parameters: { query: 'refund policy' },
		result: '{"hits": 3}',
		error: undefined,
	};

	it('renders the tool row and the answer text for an assistant message that has both', () => {
		renderMessage(
			baseMessage({
				key: 'MSG-B05',
				from: 'assistant',
				versions: [{ id: 'v-b05', content: 'Found 3 matching articles.' }],
				tools: [tool],
			})
		);

		expect(screen.getByText('search_knowledge_base')).toBeInTheDocument();
		expect(screen.getByText('Found 3 matching articles.')).toBeInTheDocument();
	});

	it('does not render the call narrative of a persisted Tool Result record as an answer', () => {
		renderMessage(
			baseMessage({
				key: 'MSG-TR',
				from: 'assistant',
				kind: 'Tool Result',
				versions: [{ id: 'v-tr', content: 'Requesting Tool: search_knowledge_base\n\n**Tool Result:**\n{"hits": 3}' }],
				tools: [tool],
			})
		);

		expect(screen.getByText('search_knowledge_base')).toBeInTheDocument();
		expect(screen.queryByText(/Requesting Tool/)).toBeNull();
	});
});

describe('ChatMessage — failed run row (U-23 / B-18)', () => {
	it('shows the error card with a Retry that re-runs the preceding user turn', async () => {
		const user = userEvent.setup();
		const onRegenerate = vi.fn();
		render(
			<MemoryRouter>
				<ChatMessage
					message={baseMessage({
						key: 'failed-AR-9',
						from: 'assistant',
						runStatus: 'Failed',
						error: 'provider exploded',
						versions: [{ id: 'failed-AR-9', content: '' }],
					})}
					status="ready"
					onFeedback={noop}
					scrollToBottomAfterPaint={noop}
					precedingUserMessage="write the report"
					onRegenerate={onRegenerate}
				/>
			</MemoryRouter>
		);

		expect(screen.getByText('provider exploded')).toBeInTheDocument();
		await user.click(screen.getByRole('button', { name: /retry/i }));
		expect(onRegenerate).toHaveBeenCalledWith('write the report');
	});
});

describe('ChatMessage — running state for tools and runs (U-11)', () => {
	it('shows the running dot on an in-flight tool and a working line while the run has no answer', () => {
		renderMessage(
			baseMessage({
				key: 'AR-RUN',
				from: 'assistant',
				runStatus: 'Started',
				versions: [{ id: 'v-run', content: '' }],
				tools: [
					{
						tool_call_id: 'call-run',
						name: 'slow_tool',
						description: 'slow_tool',
						status: 'input-available',
						parameters: {},
						result: undefined,
						error: undefined,
					},
				],
			}),
			'streaming'
		);

		expect(screen.getByText('Running')).toBeInTheDocument();
		expect(screen.getByRole('status')).toHaveTextContent('Working...');
	});

	it('does not show the working line once the run is done', () => {
		renderMessage(
			baseMessage({
				key: 'AR-DONE',
				from: 'assistant',
				versions: [{ id: 'v-done', content: 'Finished.' }],
			})
		);

		expect(screen.queryByRole('status')).toBeNull();
	});
});

describe('ChatMessage — action row (U-04a / U-02)', () => {
	const answer = (overrides: Partial<MessageType> = {}) =>
		baseMessage({ key: 'AM-A', from: 'assistant', versions: [{ id: 'AM-A', content: 'The answer.' }], ...overrides });

	it('offers Copy and Regenerate on an answer that also has tools', () => {
		renderMessage(
			answer({
				tools: [
					{
						tool_call_id: 'c1',
						name: 'lookup',
						description: 'lookup',
						status: 'output-available',
						parameters: {},
						result: '{}',
						error: undefined,
					},
				],
			})
		);
		expect(screen.getByRole('button', { name: 'Copy response' })).toBeInTheDocument();
	});

	it('keeps the action row out of layout (absolute) and hidden at rest unless it is the latest answer', () => {
		const { container } = renderMessage(answer());
		const row = screen.getByRole('button', { name: 'Copy response' }).closest('div.absolute') as HTMLElement;
		expect(row).not.toBeNull();
		expect(row.className).toContain('opacity-0');
		expect(row.className).toContain('focus-within:opacity-100');
		cleanup();
		render(
			<MemoryRouter>
				<ChatMessage message={answer()} status="ready" onFeedback={noop} scrollToBottomAfterPaint={noop} showActionsAtRest />
			</MemoryRouter>
		);
		const visible = screen.getByRole('button', { name: 'Copy response' }).closest('div.absolute') as HTMLElement;
		expect(visible.className).toContain('opacity-100');
		void container;
	});
});

describe('ChatMessage — body text size (U-05)', () => {
	it('uses the 15px body token for assistant and user text, not a 13px literal', () => {
		const { container } = renderMessage(baseMessage({ key: 'u', from: 'user' }));
		const userBody = container.querySelector('.is-user > div') as HTMLElement;
		expect(userBody.className).toContain('text-body-text');
		expect(userBody.className).not.toContain('text-[13px]');
		cleanup();
		const { container: c2 } = renderMessage(
			baseMessage({ key: 'a', from: 'assistant', versions: [{ id: 'a', content: 'Hi' }] })
		);
		const assistantBody = c2.querySelector('.is-assistant > div') as HTMLElement;
		expect(assistantBody.className).toContain('text-body-text');
		expect(assistantBody.className).not.toContain('text-[13px]');
	});
});

describe('ChatMessage — cards fill the column (U-20)', () => {
	it('lets tool rows and the error card use the full transcript column', () => {
		const { container } = renderMessage(
			baseMessage({
				key: 'AR-T',
				from: 'assistant',
				kind: 'Tool Result',
				versions: [{ id: 'v-t', content: 'narrative' }],
				tools: [
					{
						tool_call_id: 'c',
						name: 'lookup',
						description: 'lookup',
						status: 'output-available',
						parameters: {},
						result: '{}',
						error: undefined,
					},
				],
			})
		);
		expect(container.innerHTML).not.toContain('max-w-chat-measure');
		cleanup();
		const { container: c2 } = renderMessage(
			baseMessage({ key: 'AR-E', from: 'assistant', runStatus: 'Failed', error: 'boom', versions: [{ id: 'e', content: '' }] })
		);
		expect(c2.innerHTML).not.toContain('max-w-chat-measure');
		expect(c2.innerHTML).not.toContain('max-w-xl');
	});
});

describe('ChatMessage — a tool call parked behind an approval card', () => {
	const parkedMessage = () =>
		baseMessage({
			key: 'AR-0090',
			from: 'assistant',
			versions: [{ id: 'v-90', content: '' }],
			tools: [
				{
					tool_call_id: 'call-90',
					name: 'send_whatsapp_template',
					description: 'send_whatsapp_template',
					status: 'output-available',
					parameters: { to: '+10000000000' },
					result: undefined,
					error: undefined,
				},
			],
		});

	const renderWithConfirmation = (state: 'pending' | 'executed' | 'denied') =>
		render(
			<MemoryRouter>
				<ChatMessage
					message={parkedMessage()}
					status="ready"
					onFeedback={noop}
					scrollToBottomAfterPaint={noop}
					confirmationOverrides={{
						'ATC-1': {
							type: 'confirmation_request',
							id: 'ATC-1',
							tool: 'send_whatsapp_template',
							state,
							summary: { action: null, recipient_count: null, template: null, channel: null, sample: null },
							expires_at: null,
						},
					}}
				/>
			</MemoryRouter>
		);

	it('reads "needs approval", not "done", and has no row buttons while the confirmation is pending', () => {
		renderWithConfirmation('pending');

		expect(screen.getByText('needs approval')).toBeInTheDocument();
		expect(screen.queryByText('done')).not.toBeInTheDocument();
		expect(screen.queryByRole('button', { name: 'Allow' })).not.toBeInTheDocument();
	});

	it('reads "denied", not "done", once the confirmation has been denied', () => {
		renderWithConfirmation('denied');

		expect(screen.getByText('denied')).toBeInTheDocument();
		expect(screen.queryByText('done')).not.toBeInTheDocument();
	});

	it('reads "cancelled" with no Retry once the user cancelled the parked approval (call is failed server-side)', () => {
		render(
			<MemoryRouter>
				<ChatMessage
					message={baseMessage({
						key: 'AR-0099',
						from: 'assistant',
						versions: [{ id: 'v-99', content: '' }],
						tools: [
							{
								tool_call_id: 'call-c',
								name: 'send_whatsapp_template',
								description: 'send_whatsapp_template',
								status: 'output-error' as const,
								parameters: {},
								result: undefined,
								error: 'Approval expired',
							},
						],
					})}
					status="ready"
					onFeedback={noop}
					scrollToBottomAfterPaint={noop}
					confirmationOverrides={{
						'ATC-9': {
							type: 'confirmation_request',
							id: 'ATC-9',
							tool: 'send_whatsapp_template',
							tool_call_id: 'call-c',
							state: 'expired',
							reason: 'cancelled',
							summary: { action: null, recipient_count: null, template: null, channel: null, sample: null },
							expires_at: null,
						},
					}}
				/>
			</MemoryRouter>
		);

		expect(screen.getByText('cancelled')).toBeInTheDocument();
		expect(screen.queryByText('failed')).not.toBeInTheDocument();
		expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();
	});

	it('reads "done" once the confirmation has been executed', () => {
		renderWithConfirmation('executed');

		expect(screen.getByText('done')).toBeInTheDocument();
	});

	it('relabels only the call a confirmation belongs to, not every call of the same tool', () => {
		const call = (id: string) => ({
			tool_call_id: id,
			name: 'send_whatsapp_template',
			description: 'send_whatsapp_template',
			status: 'output-available' as const,
			parameters: {},
			result: undefined,
			error: undefined,
		});
		const conf = (id: string, callId: string, state: 'pending' | 'denied') => ({
			type: 'confirmation_request' as const,
			id,
			tool: 'send_whatsapp_template',
			tool_call_id: callId,
			state,
			summary: { action: null, recipient_count: null, template: null, channel: null, sample: null },
			expires_at: null,
		});
		// One message per call, as in a conversation: every message gets the same conversation-wide map.
		const overrides = {
			'ATC-2': conf('ATC-2', 'call-denied', 'denied'),
			'ATC-3': conf('ATC-3', 'call-parked', 'pending'),
		};
		render(
			<MemoryRouter>
				{['call-ok', 'call-denied', 'call-parked'].map((id, i) => (
					<ChatMessage
						key={id}
						message={baseMessage({
							key: `AR-009${i + 1}`,
							from: 'assistant',
							versions: [{ id: `v-9${i + 1}`, content: '' }],
							tools: [call(id)],
						})}
						status="ready"
						onFeedback={noop}
						scrollToBottomAfterPaint={noop}
						confirmationOverrides={overrides}
					/>
				))}
			</MemoryRouter>
		);

		expect(screen.getAllByText('denied')).toHaveLength(1);
		expect(screen.getAllByText('needs approval')).toHaveLength(1);
		expect(screen.getAllByText('done')).toHaveLength(1);
	});

	describe('chips after a reload (real persisted shape)', () => {
		const requestJson = (state: string, callId: string | null, extra: Record<string, unknown> = {}) =>
			JSON.stringify({ type: 'confirmation_request', id: 'ATC-9', tool: 'send_whatsapp_template', tool_call_id: callId, state, summary: { action: 'Send' }, expires_at: '2099-01-01T00:00:00Z', ...extra });
		const row = (id: string, result: string | undefined, status: 'output-available' | 'output-error' = 'output-available') => ({
			tool_call_id: id, name: 'send_whatsapp_template', description: 'send_whatsapp_template', status, parameters: {}, result,
			error: status === 'output-error' ? 'Approval expired' : undefined,
		});
		const renderRow = (tool: ReturnType<typeof row>, opts: { overrides?: Record<string, unknown>; resolutions?: Record<string, unknown> } = {}) =>
			render(
				<MemoryRouter>
					<ChatMessage
						message={baseMessage({ key: 'AR-R1', from: 'assistant', kind: 'Tool Result', versions: [{ id: 'v-r1', content: '' }], tools: [tool] })}
						status="ready"
						onFeedback={noop}
						scrollToBottomAfterPaint={noop}
						confirmationOverrides={opts.overrides as never}
						confirmationResolutions={opts.resolutions as never}
						precedingUserMessage="hi"
						onRegenerate={noop}
					/>
				</MemoryRouter>
			);
		const cancelledResolution = { 'ATC-9': { id: 'ATC-9', state: 'expired', outcome: null, reason: 'cancelled' } };
		const conf = (state: string, callId: string | null, extra: Record<string, unknown> = {}) => ({
			'ATC-9': { type: 'confirmation_request', id: 'ATC-9', tool: 'send_whatsapp_template', tool_call_id: callId, state, summary: { action: null, recipient_count: null, template: null, channel: null, sample: null }, expires_at: null, ...extra },
		});

		it('parked request row (Completed, real id) + cancelled confirmation_result reads cancelled', () => {
			renderRow(row('call_1', requestJson('pending', 'call_1')), { resolutions: cancelledResolution });
			expect(screen.getByText('cancelled')).toBeInTheDocument();
			expect(screen.queryByText('Retry')).toBeNull();
		});
		it('same shape on a legacy temp-id row (request has the real id) still reads cancelled', () => {
			renderRow(row('temp-AM-1-send_whatsapp_template', requestJson('pending', 'call_1')), { resolutions: cancelledResolution });
			expect(screen.getByText('cancelled')).toBeInTheDocument();
		});
		it('a cancelled request whose call is Failed reads cancelled, no Retry', () => {
			renderRow(row('call_1', requestJson('pending', 'call_1'), 'output-error'), { resolutions: cancelledResolution });
			expect(screen.getByText('cancelled')).toBeInTheDocument();
			expect(screen.queryByText('Retry')).toBeNull();
		});
		it.each([['real id', 'call_1'], ['legacy temp id', 'temp-AM-1-send_whatsapp_template']])('pending approval after reload keeps "needs approval" (%s)', (_n, id) => {
			renderRow(row(id, undefined), { overrides: conf('pending', 'call_1') });
			expect(screen.getByText('needs approval')).toBeInTheDocument();
		});
		it.each([['real id', 'call_1'], ['legacy temp id', 'temp-AM-1-send_whatsapp_template']])('denied approval after reload reads denied (%s)', (_n, id) => {
			renderRow(row(id, undefined), { overrides: conf('denied', 'call_1') });
			expect(screen.getByText('denied')).toBeInTheDocument();
		});
		describe('Awaiting Approval history row (never updated server-side)', () => {
			const awaiting = () => ({ ...row('call_1', undefined), status: 'input-available' as never });
			const res = (state: string, extra: Record<string, unknown> = {}) => ({ 'ATC-9': { id: 'ATC-9', state, outcome: null, toolCallId: 'call_1', ...extra } });
			it('cancelled outcome keyed by call id reads cancelled, no Retry', () => {
				renderRow(awaiting(), { resolutions: res('expired', { reason: 'cancelled' }) });
				expect(screen.getByText('cancelled')).toBeInTheDocument();
				expect(screen.queryByText('Retry')).toBeNull();
			});
			it('denied outcome reads denied', () => {
				renderRow(awaiting(), { resolutions: res('denied') });
				expect(screen.getByText('denied')).toBeInTheDocument();
			});
			it('executed outcome reads done', () => {
				renderRow(awaiting(), { resolutions: res('executed') });
				expect(screen.getByText('done')).toBeInTheDocument();
			});
			it('an outcome for another call id leaves the row alone', () => {
				renderRow({ ...awaiting(), tool_call_id: 'call_2' }, { resolutions: res('denied') });
				expect(screen.queryByText('denied')).toBeNull();
			});
			it('a pending confirmation keeps it at needs approval', () => {
				renderRow(awaiting(), { overrides: conf('pending', 'call_1') });
				expect(screen.getByText('needs approval')).toBeInTheDocument();
			});
		});

		it('a confirmation for a different real call id does not relabel this call', () => {
			renderRow(row('call_2', undefined), { overrides: conf('denied', 'call_1') });
			expect(screen.queryByText('denied')).toBeNull();
		});
	});

	describe('cancelled chip matching', () => {
		const call = (id: string, status: 'output-available' | 'output-error'): { tool_call_id: string; name: string; description: string; status: 'output-available' | 'output-error'; parameters: Record<string, never>; result: string | undefined; error: string | undefined } => ({
			tool_call_id: id,
			name: 'send_whatsapp_template',
			description: 'send_whatsapp_template',
			status: status as 'output-available' | 'output-error',
			parameters: {},
			result: undefined,
			error: status === 'output-error' ? 'Approval expired' : undefined,
		});
		const cancelledConf = (callId: string) => ({
			'ATC-1': {
				type: 'confirmation_request' as const,
				id: 'ATC-1',
				tool: 'send_whatsapp_template',
				tool_call_id: callId,
				state: 'expired' as const,
				reason: 'cancelled' as const,
				summary: { action: null, recipient_count: null, template: null, channel: null, sample: null },
				expires_at: null,
			},
		});
		const renderCalls = (calls: ReturnType<typeof call>[], overrides: ReturnType<typeof cancelledConf>) =>
			render(
				<MemoryRouter>
					{calls.map((c, i) => (
						<ChatMessage
							key={`${c.tool_call_id}-${i}`}
							message={baseMessage({
								key: `AR-07${i}`,
								from: 'assistant',
								versions: [{ id: `v-07${i}`, content: '' }],
								tools: [c],
							})}
							status="ready"
							onFeedback={noop}
							scrollToBottomAfterPaint={noop}
							confirmationOverrides={overrides}
							precedingUserMessage="hi"
							onRegenerate={noop}
						/>
					))}
				</MemoryRouter>
			);

		it('after a reload (no live overrides) the chip derives cancelled from the persisted cancelled result', () => {
			const payload = JSON.stringify({ type: 'confirmation_result', id: 'ATC-1', tool: 'send_whatsapp_template', state: 'expired', reason: 'cancelled', result: null });
			const failed = { ...call('b', 'output-error'), result: payload };
			const other = call('a', 'output-available');
			renderCalls([other, failed], {} as ReturnType<typeof cancelledConf>);
			expect(screen.getAllByText('cancelled')).toHaveLength(1);
			expect(screen.queryByText('Retry')).toBeNull();
		});

		it('a persisted timeout expiry (no cancelled reason) does not draw a cancelled chip', () => {
			const payload = JSON.stringify({ type: 'confirmation_result', id: 'ATC-1', tool: 'send_whatsapp_template', state: 'expired', result: null });
			renderCalls([{ ...call('b', 'output-error'), result: payload }], {} as ReturnType<typeof cancelledConf>);
			expect(screen.queryByText('cancelled')).toBeNull();
		});

		it('marks only the cancelled call among several calls of the same tool', () => {
			renderCalls([call('a', 'output-available'), call('b', 'output-error'), call('c', 'output-available')], cancelledConf('b'));
			expect(screen.getAllByText('cancelled')).toHaveLength(1);
			expect(screen.getAllByText('done')).toHaveLength(2);
		});

		it('without a tool_call_id, only a failed call is claimed and completed calls alone', () => {
			const overrides = cancelledConf('b');
			(overrides['ATC-1'] as { tool_call_id?: string }).tool_call_id = undefined;
			renderCalls(
				[call('a', 'output-available'), call('b', 'output-error'), call('d', 'output-available')],
				overrides
			);
			expect(screen.getAllByText('cancelled')).toHaveLength(1);
			expect(screen.getAllByText('done')).toHaveLength(2);
		});

		it('an id match is authoritative: the matching call shows cancelled even if it was recorded as completed', () => {
			renderCalls([call('a', 'output-available'), call('b', 'output-available')], cancelledConf('b'));
			expect(screen.getAllByText('cancelled')).toHaveLength(1);
			expect(screen.getAllByText('done')).toHaveLength(1);
		});

		it('shows Retry on a failed chip but not on the same chip once its confirmation was cancelled', () => {
			const failed = call('b', 'output-error');
			const { unmount } = renderCalls([failed], {} as ReturnType<typeof cancelledConf>);
			expect(screen.getByText('failed')).toBeInTheDocument();
			expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
			unmount();

			renderCalls([failed], cancelledConf('b'));
			expect(screen.getByText('cancelled')).toBeInTheDocument();
			expect(screen.queryByText('failed')).not.toBeInTheDocument();
			expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();
		});

		it('two id-less cancelled confirmations claim two different failed calls in one grouped message', async () => {
			const idLess = (id: string) => {
				const c = cancelledConf('x')['ATC-1'] as { tool_call_id?: string; id: string };
				return { ...c, id, tool_call_id: undefined };
			};
			const overrides = { 'ATC-1': idLess('ATC-1'), 'ATC-2': idLess('ATC-2') } as unknown as ReturnType<typeof cancelledConf>;
			const { container } = render(
				<MemoryRouter>
					<ChatMessage
						message={baseMessage({
							key: 'AR-080',
							from: 'assistant',
							versions: [{ id: 'v-080', content: '' }],
							tools: [call('a', 'output-error'), call('b', 'output-error'), call('c', 'output-error'), call('d', 'output-available')],
						})}
						status="ready"
						onFeedback={noop}
						scrollToBottomAfterPaint={noop}
						confirmationOverrides={overrides}
					/>
				</MemoryRouter>
			);
			// Several tools in one message collapse into a group: expand it via its trigger.
			await userEvent.click(screen.getByText('Ran 4 tools'));
			const count = (state: string) => container.querySelectorAll(`[data-status="${state}"]`).length;
			expect(count('output-cancelled')).toBe(2); // a and b claimed, one each
			expect(count('output-error')).toBe(1); // c stays failed: only two confirmations
			expect(count('output-available')).toBe(1); // d completed, never claimed
		});

		it('keeps a completed call completed when the id-less cancel has no failed call to claim', () => {
			const overrides = cancelledConf('x');
			(overrides['ATC-1'] as { tool_call_id?: string }).tool_call_id = undefined;
			renderCalls([call('a', 'output-available'), call('b', 'output-available')], overrides);
			expect(screen.queryByText('cancelled')).not.toBeInTheDocument();
			expect(screen.getAllByText('done')).toHaveLength(2);
		});
	});
});
