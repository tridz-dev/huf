// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { parseFlowRenderEnvelope, renderToolResultCard } from './index';
import { liveToolResult } from '../../hub/hubLive';

vi.mock('sonner', () => ({ toast: { info: vi.fn(), success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/frappe-sdk', () => ({ call: { post: vi.fn(), get: vi.fn() }, db: { getDoc: vi.fn().mockResolvedValue({}), getDocList: vi.fn().mockResolvedValue([]) }, auth: {}, frappe: {} }));
afterEach(cleanup);

const ORIGINAL = "Original still runs: every day at 9:00 AM. This is an unpublished draft copy of 'Daily digest'.";
const problem = { node_id: 'end', field: 'config.value', code: 'SCHEMA', message: 'End: Value is required.', fix: 'Set the End step value to {"$from": "input"}.' };

// Shapes of fork_flow_to_draft / update_flow_draft (saved) / preview_flow_publish on a copy, as the server sends them.
const fork = {
	user_message: ORIGINAL, ok: true, flow_id: 'F2', flow_name: 'Daily digest (copy)', flow_url: '/huf/flows/F2', forked_from: 'F1',
	needs_setup: [], status: 'Draft', is_draft_copy: true, original_flow_id: 'F1', original_still_active: true, original_trigger: 'every day at 9:00 AM',
	next_step: 'Apply the requested changes ...',
};
const update = { ...fork, applied: true, saved: true, version: 2, validation_problems: [problem], publishable: false, warnings: [], summary: { nodes: [] } };
const preview = {
	user_message: ORIGINAL, is_draft_copy: true, original_flow_id: 'F1', flow_id: 'F2', status: 'Draft', publishable: false,
	diff: { identical: false, added: [{ id: 'end', type: 'output' }], removed: [], changed: [], edges: { added: [], removed: [] } },
	validation: { ok: false, errors: [], issues: [{ node_id: 'end', message: 'End: Value is required.' }], warnings: [] },
	render: { kind: 'flow_diff', data: { flow_id: 'F2', diff: { identical: false, added: [{ id: 'end', type: 'output' }], removed: [], changed: [], edges: { added: [], removed: [] } }, validation: { ok: false, issues: [{ node_id: 'end', message: 'End: Value is required.' }] }, user_message: ORIGINAL } },
};
const event = (result: unknown) => ({ type: 'tool_call_completed' as const, tool_result: result as Record<string, unknown>, result: JSON.stringify(result) });
const shown = (raw: unknown) => render(<MemoryRouter>{renderToolResultCard(raw)}</MemoryRouter>);

describe('cards for a draft copy', () => {
	it('live events for fork, saved update and preview are all kept as cards', () => {
		for (const result of [fork, update, preview]) expect(liveToolResult(event(result))).not.toBeNull();
	});
	it('a fork result without a render envelope becomes a draft card with the original line', () => {
		expect(parseFlowRenderEnvelope(JSON.stringify(fork))?.kind).toBe('flow_draft');
		shown(JSON.stringify(fork));
		expect(screen.getByLabelText('Flow draft')).toBeTruthy();
		expect(screen.getByRole('note').textContent).toContain('Original still runs: every day at 9:00 AM');
	});
	it('a saved update lists what is unfinished with its fix', () => {
		shown({ output: JSON.stringify(update) });
		expect(screen.getByText(/Fix: Set the End step value/)).toBeTruthy();
	});
	it('a copy preview shows the diff, the validation and the original line', () => {
		shown(preview);
		expect(screen.getByLabelText('Flow changes')).toBeTruthy();
		expect(screen.getByLabelText('Flow validation')).toBeTruthy();
		expect(screen.getByRole('note').textContent).toContain('Original still runs');
	});
	it('a preview-only or failed draft result is not a card', () => {
		expect(parseFlowRenderEnvelope(JSON.stringify({ ...update, saved: false }))).toBeNull();
		expect(parseFlowRenderEnvelope(JSON.stringify({ ok: false, flow_id: 'F2', is_draft_copy: true }))).toBeNull();
	});
});
