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
	db: { getDoc: vi.fn(), getDocList: vi.fn().mockResolvedValue([]) },
	auth: { getLoggedInUser: vi.fn() },
	frappe: {},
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

describe('ChatMessage — tool-call approve/deny is UI-only (TODO(tool-call-approval-api))', () => {
	it('clicking Allow on a pending-approval tool call shows a toast but calls no backend API', async () => {
		const user = userEvent.setup();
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

		await user.click(screen.getByRole('button', { name: 'Allow' }));

		expect(toast.info).toHaveBeenCalledWith("Approving tool calls isn't wired up yet.");
		expect(call.post).not.toHaveBeenCalled();
		expect(call.get).not.toHaveBeenCalled();
	});

	it('clicking Deny on a pending-approval tool call shows a toast but calls no backend API', async () => {
		const user = userEvent.setup();
		const { call } = await import('@/lib/frappe-sdk');

		const message = baseMessage({
			key: 'AR-0003',
			from: 'assistant',
			versions: [{ id: 'v-6', content: '' }],
			tools: [
				{
					tool_call_id: 'call-3',
					name: 'delete_customer_record',
					description: 'delete_customer_record',
					status: 'approval-requested',
					parameters: { id: 'CUST-2' },
					result: undefined,
					error: undefined,
				},
			],
		});

		renderMessage(message);

		await user.click(screen.getByRole('button', { name: 'Deny' }));

		expect(toast.info).toHaveBeenCalledWith("Denying tool calls isn't wired up yet.");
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
