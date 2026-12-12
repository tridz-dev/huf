// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { finishHubTurn } from './hubTurn';
import { HubConversationView } from './HubConversationView';

vi.mock('sonner', () => ({ toast: { info: vi.fn(), success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/frappe-sdk', () => ({ call: { post: vi.fn(), get: vi.fn() }, db: { getDocList: vi.fn().mockResolvedValue([]) }, auth: {}, frappe: {} }));
vi.mock('@/contexts/UserContext', () => ({ useUser: () => ({ user: { full_name: 'Test User' } }) }));
afterEach(cleanup);

const props = {
	inputValue: '', setInputValue: () => {}, onSend: () => {}, showSlashMenu: false, slashQuery: '', onSlashSelect: () => {}, onNewChat: () => {},
};
const view = (isStreaming: boolean, last: 'assistant' | 'user' = 'assistant') => render(
	<MemoryRouter>
		<HubConversationView {...props} isStreaming={isStreaming} messages={[{ role: 'user', content: 'hi' }, ...(last === 'assistant' ? [{ role: 'assistant' as const, content: 'All done.' }] : [])]} />
	</MemoryRouter>,
);

describe('Hub typing indicator', () => {
	it('is shown while the reply streams', () => {
		view(true);
		expect(screen.getByTestId('hub-typing-indicator')).toBeTruthy();
	});
	it('is gone once the reply has finished', () => {
		view(false);
		expect(screen.queryByTestId('hub-typing-indicator')).toBeNull();
	});
	it('is shown while a sent message waits for its reply', () => {
		view(false, 'user');
		expect(screen.getByTestId('hub-typing-indicator')).toBeTruthy();
	});
});

describe('finishHubTurn', () => {
	it('ends streaming before the tool results are fetched, even if that fetch never returns', () => {
		const order: string[] = [];
		void finishHubTurn('RUN-1', {
			endStreaming: () => order.push('end'),
			loadToolResults: () => { order.push('load'); return new Promise<string[]>(() => {}); },
			showToolResults: () => order.push('show'),
		});
		expect(order).toEqual(['end', 'load']);
	});
	it('shows the results it fetched', async () => {
		const shown = vi.fn();
		await finishHubTurn('RUN-1', { endStreaming: vi.fn(), loadToolResults: async () => ['r1'], showToolResults: shown });
		expect(shown).toHaveBeenCalledWith(['r1']);
	});
	it('still ends streaming when there is no run id or the fetch fails', async () => {
		const end = vi.fn();
		await finishHubTurn(undefined, { endStreaming: end, loadToolResults: vi.fn(), showToolResults: vi.fn() });
		await finishHubTurn('RUN-1', { endStreaming: end, loadToolResults: async () => { throw new Error('x'); }, showToolResults: vi.fn() });
		expect(end).toHaveBeenCalledTimes(2);
	});
});
