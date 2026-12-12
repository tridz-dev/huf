// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { FlowBuilderCard, flowCanvasPath, parseFlowRenderEnvelope, renderFlowBuilderResult } from './index';

vi.mock('sonner', () => ({ toast: { info: vi.fn(), success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/frappe-sdk', () => ({ call: { post: vi.fn(), get: vi.fn() }, db: {}, auth: {}, frappe: {} }));
afterEach(cleanup);

const wrap = (n: React.ReactNode) => render(<MemoryRouter>{n}</MemoryRouter>);

describe('parseFlowRenderEnvelope', () => {
	it('parses objects and JSON strings', () => {
		const env = { render: { kind: 'flow_diff', data: { flow_id: 'F1' } } };
		expect(parseFlowRenderEnvelope(env)?.kind).toBe('flow_diff');
		expect(parseFlowRenderEnvelope(JSON.stringify(env))?.data.flow_id).toBe('F1');
	});
	it('rejects unknown kinds, bad json and non-objects (generic fallback)', () => {
		expect(parseFlowRenderEnvelope({ render: { kind: 'other', data: {} } })).toBeNull();
		expect(parseFlowRenderEnvelope('{"render": nope')).toBeNull();
		expect(parseFlowRenderEnvelope('plain')).toBeNull();
		expect(parseFlowRenderEnvelope(null)).toBeNull();
		expect(parseFlowRenderEnvelope({ render: { kind: 'flow_diff', data: [] } })).toBeNull();
	});
	it('builds an encoded canvas path', () => {
		expect(flowCanvasPath('a b/c')).toBe('/flows/a%20b%2Fc');
	});
});

describe('flow builder cards', () => {
	it('renders a diff with a canvas link', () => {
		wrap(
			<FlowBuilderCard
				envelope={{
					kind: 'flow_diff',
					data: { flow_id: 'F1', diff: { added: [{ id: 'n2', type: 'send' }], removed: [], changed: [{ id: 'n1', fields: ['config'] }], edges: { added: [{ source: 'n1', target: 'n2' }], removed: [] } } },
				}}
			/>,
		);
		expect(screen.getByText('n2 (send)')).toBeTruthy();
		expect(screen.getByText('n1: config')).toBeTruthy();
		expect(screen.getByText('n1 → n2')).toBeTruthy();
		expect(screen.getByRole('link', { name: /Open flow F1 in canvas/ }).getAttribute('href')).toBe('/flows/F1');
	});
	it('lists changed config keys, hides secrets and labels layout-only moves', () => {
		const changed = [
			{ id: 'trigger_schedule_1', fields: ['config.cron'], layout_only: false, details: [{ path: 'config.cron', before: '0 9 * * *', after: '0 8 * * *' }] },
			{ id: 'hook', fields: ['config.secret'], layout_only: false, details: [{ path: 'config.secret', hidden: true }] },
			{ id: 'end', fields: ['_position.x'], layout_only: true, details: [] },
		];
		wrap(<FlowBuilderCard envelope={{ kind: 'flow_diff', data: { flow_id: 'F2', user_message: "Compared with the original flow 'Daily' by name.", diff: { added: [], removed: [], changed, edges: { added: [], removed: [] } } } }} />);
		expect(screen.getByText('trigger_schedule_1: cron: 0 9 * * * -> 0 8 * * *')).toBeTruthy();
		expect(screen.getByText('hook: secret changed')).toBeTruthy();
		expect(screen.getByText('end: moved on the canvas (layout only)')).toBeTruthy();
		expect(screen.getByRole('note').textContent).toContain('original flow');
		expect(screen.queryByText(/Steps added/)).toBeNull();
	});
	it('shows identical diff as no changes', () => {
		wrap(<FlowBuilderCard envelope={{ kind: 'flow_diff', data: { diff: { identical: true } } }} />);
		expect(screen.getByText('No changes.')).toBeTruthy();
		expect(screen.queryByRole('link')).toBeNull();
	});
	it('renders validation errors', () => {
		wrap(<FlowBuilderCard envelope={{ kind: 'flow_validation', data: { ok: false, errors: [{ node_id: 'n1', message: 'Pick an agent' }], permission_gaps: [{ node_id: 'n2', code: 'PERMISSION_DENIED' }] } }} />);
		expect(screen.getByText('Validation found problems')).toBeTruthy();
		expect(screen.getByText('n1: Pick an agent')).toBeTruthy();
		expect(screen.getByText('n2: PERMISSION_DENIED')).toBeTruthy();
	});
	it('renders a passing validation and a dry run', () => {
		wrap(<FlowBuilderCard envelope={{ kind: 'flow_validation', data: { ok: true } }} />);
		expect(screen.getByText('Validation passed')).toBeTruthy();
		cleanup();
		wrap(<FlowBuilderCard envelope={{ kind: 'flow_dry_run', data: { status: 'not_runnable', message: 'Finish the flow before running it.', trace: [{ node_id: 'n1', status: 'ok' }] } }} />);
		expect(screen.getByText('Test run: not_runnable')).toBeTruthy();
		expect(screen.getByText('n1: ok')).toBeTruthy();
	});
	it('embeds the approval card when a confirmation request is present', () => {
		const raw = { type: 'confirmation_request', id: 'C1', state: 'pending', tool: 'publish_flow_draft', summary: { title: 'Publish', lines: [] }, render: { kind: 'flow_diff', data: {} } };
		const node = renderFlowBuilderResult(JSON.stringify(raw));
		expect(node).not.toBeNull();
		wrap(<>{node}</>);
		expect(screen.getByText('Flow changes')).toBeTruthy();
	});
	it('returns null for unknown payloads', () => {
		expect(renderFlowBuilderResult('{"ok":true}')).toBeNull();
	});
});
