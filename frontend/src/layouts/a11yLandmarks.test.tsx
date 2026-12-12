// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { PageFrame } from './PageFrame';
import { UnifiedLayout } from './UnifiedLayout';

vi.mock('../components/app-sidebar', () => ({ AppSidebar: () => <button>Hub nav</button> }));
vi.mock('../components/ApprovalsBell', () => ({ ApprovalsBell: () => null }));
vi.mock('../components/ExecutionApprovalsBell', () => ({ ExecutionApprovalsBell: () => null }));
vi.mock('../contexts/PermissionsContext', () => ({ usePermissions: () => ({ hasCapability: () => true }) }));

beforeAll(() => {
	window.matchMedia ??= ((query: string) => ({
		matches: false, media: query, addEventListener: () => {}, removeEventListener: () => {},
		addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false, onchange: null,
	})) as unknown as typeof window.matchMedia;
});

const show = (page: React.ReactNode, path = '/executions') =>
	render(<MemoryRouter initialEntries={[path]}><UnifiedLayout>{page}</UnifiedLayout></MemoryRouter>);

describe('shell landmarks', () => {
	it('has exactly one main', () => {
		show(<div>body</div>);
		expect(screen.getAllByRole('main')).toHaveLength(1);
	});
	it('adds a hidden h1 from the route title when the page has none', async () => {
		show(<div>body</div>);
		const h = await screen.findAllByRole('heading', { level: 1 });
		expect(h).toHaveLength(1);
		expect(h[0].textContent).toBe('Executions');
	});
	it('does not add a second h1 when the page has one', () => {
		show(<PageFrame title="Runs">rows</PageFrame>);
		expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
	});
	it('skip link is first focusable and moves focus to main', async () => {
		show(<div>body</div>);
		const user = userEvent.setup();
		await user.tab();
		const link = screen.getByRole('link', { name: 'Skip to main content' });
		expect(document.activeElement).toBe(link);
		await user.keyboard('{Enter}');
		expect(document.activeElement).toBe(screen.getByRole('main'));
	});
});
