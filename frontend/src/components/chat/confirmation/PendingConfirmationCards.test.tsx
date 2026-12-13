// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { PendingConfirmationCards } from './PendingConfirmationCards';
import type { ToolConfirmation } from '@/services/toolConfirmation/toolConfirmationApi';

vi.mock('sonner', () => ({ toast: { info: vi.fn(), success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/frappe-sdk', () => ({ call: { post: vi.fn(), get: vi.fn() }, db: {}, auth: {}, frappe: {} }));

afterEach(cleanup);

const base: ToolConfirmation = {
	type: 'confirmation_request',
	id: 'ATC-1',
	tool: 'remote_site:create_document',
	state: 'pending',
	summary: { action: 'Create document on the remote site: Customer', recipient_count: null, template: null, channel: null, sample: null },
	expires_at: null,
};
const noop = () => undefined;

describe('PendingConfirmationCards', () => {
	it('keeps an approved request on screen as running until its outcome lands', () => {
		render(<PendingConfirmationCards confirmations={{ 'ATC-1': { ...base, state: 'approved' } }} messages={[]} onUpdated={noop} onDecided={noop} />);
		expect(screen.getByTestId('tool-confirmation-card').getAttribute('data-state')).toBe('approved');
		expect(screen.getByTestId('confirmation-state').textContent).toContain('Running');
		expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
	});

	it('removes the card once the outcome is recorded', () => {
		const resolutions = { 'ATC-1': { id: 'ATC-1', state: 'executed' as const, outcome: null } };
		render(<PendingConfirmationCards confirmations={{ 'ATC-1': { ...base, state: 'approved' } }} messages={[]} resolutions={resolutions} onUpdated={noop} onDecided={noop} />);
		expect(screen.queryByTestId('tool-confirmation-card')).toBeNull();
	});

	it('still hides a denied request', () => {
		render(<PendingConfirmationCards confirmations={{ 'ATC-1': { ...base, state: 'denied' } }} messages={[]} onUpdated={noop} onDecided={noop} />);
		expect(screen.queryByTestId('tool-confirmation-card')).toBeNull();
	});
});
