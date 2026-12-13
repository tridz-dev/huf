// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

import { MessageActions, formatMessageTime } from './MessageActions';

afterEach(() => cleanup());

vi.mock('sonner', () => ({ toast: { info: vi.fn(), success: vi.fn(), error: vi.fn() } }));

function renderActions(props: Partial<React.ComponentProps<typeof MessageActions>> = {}) {
	const onFeedback = vi.fn();
	const onRegenerate = vi.fn();
	render(
		<MemoryRouter>
			<MessageActions
				content="Hello"
				agentMessageId="AM-1"
				agentRunId="AR-1"
				model="gpt-5.4-mini"
				createdAt="2026-12-12 15:42:00"
				onFeedback={onFeedback}
				onRegenerate={onRegenerate}
				{...props}
			/>
		</MemoryRouter>
	);
	return { onFeedback, onRegenerate };
}

describe('MessageActions (U-04a)', () => {
	it('shows Copy and Regenerate directly, with no per-message stats link', () => {
		renderActions();
		expect(screen.getByRole('button', { name: 'Copy response' })).toBeInTheDocument();
		expect(screen.getByRole('button', { name: 'Regenerate response' })).toBeInTheDocument();
		expect(screen.queryByRole('link')).toBeNull();
		expect(screen.queryByRole('button', { name: /helpful/i })).toBeNull();
	});

	it('regenerates from the visible button', async () => {
		const { onRegenerate } = renderActions();
		await userEvent.setup().click(screen.getByRole('button', { name: 'Regenerate response' }));
		expect(onRegenerate).toHaveBeenCalledOnce();
	});

	it('keeps thumbs and run details in the overflow menu', async () => {
		const user = userEvent.setup();
		const { onFeedback } = renderActions();
		await user.click(screen.getByRole('button', { name: 'More actions' }));
		expect(await screen.findByRole('menuitem', { name: /Not helpful/ })).toBeInTheDocument();
		expect(screen.getByRole('menuitem', { name: /Run details/ })).toBeInTheDocument();
		await user.click(screen.getByRole('menuitem', { name: /^Helpful/ }));
		expect(onFeedback).toHaveBeenCalledWith('Thumbs Up', { agentMessageId: 'AM-1' });
	});

	it('shows the saved feedback as pressed after a reload and does not post it again', async () => {
		const { onFeedback } = renderActions({ initialFeedback: 'Thumbs Up' });
		expect(screen.getByTestId('feedback-pressed')).toHaveAttribute('data-feedback', 'Thumbs Up');
		const user = userEvent.setup();
		await user.click(screen.getByRole('button', { name: 'More actions' }));
		const helpful = await screen.findByRole('menuitem', { name: /^Helpful/ });
		expect(helpful).toHaveAttribute('aria-disabled', 'true');
		await user.click(helpful);
		expect(onFeedback).not.toHaveBeenCalled();
	});

	it('renders a `model · time` micro line', () => {
		renderActions();
		const line = screen.getByTestId('message-micro').textContent ?? '';
		expect(line.startsWith('gpt-5.4-mini · ')).toBe(true);
	});

	it('is reachable by keyboard (buttons are tabbable)', async () => {
		renderActions();
		const user = userEvent.setup();
		await user.tab();
		expect(screen.getByRole('button', { name: 'Copy response' })).toHaveFocus();
		await user.tab();
		expect(screen.getByRole('button', { name: 'Regenerate response' })).toHaveFocus();
	});
});

describe('formatMessageTime', () => {
	it('returns time only for today and adds the date otherwise', () => {
		const now = new Date('2026-12-12T20:00:00');
		expect(formatMessageTime('2026-12-12 15:42:00', now)).not.toContain(',');
		expect(formatMessageTime('2026-12-10 15:42:00', now)).toContain(',');
		expect(formatMessageTime('garbage', now)).toBe('');
		expect(formatMessageTime(undefined, now)).toBe('');
	});
});
