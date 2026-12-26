// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useRef } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { AppShellFrame } from './AppShellFrame';
import { FallbackH1, MAIN_ID, SkipLink } from './a11yLandmarks';
import { getPageTitle } from './pageTitle';
import { UnifiedLayout } from './UnifiedLayout';
import { WorkSurfaceFrame } from './WorkSurfaceFrame';
import { SidebarProvider } from '@/components/ui/sidebar';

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
afterEach(cleanup);

function Harness({ title = 'Fallback title', children }: { title?: string; children?: React.ReactNode }) {
	const ref = useRef<HTMLElement>(null);
	return (
		<main ref={ref} id={MAIN_ID} tabIndex={-1}>
			<FallbackH1 mainRef={ref} title={title} />
			{children}
		</main>
	);
}

describe('pageTitle', () => {
	it.each([
		['/', 'Dashboard'], ['/agents/x', 'Agent'], ['/flows', 'Flows'], ['/procedures/1', 'Procedures'], ['/data', 'Data'],
		['/ai', 'AI'], ['/providers', 'Own API keys'], ['/integration-services', 'Integration catalog'], ['/integrations', 'Integrations'],
		['/gateways', 'Gateways'], ['/telegram', 'Telegram'], ['/settings', 'Settings'], ['/playground', 'Playground'], ['/console', 'Playground'],
		['/help', 'Help'], ['/chat/1', 'Chat'], ['/executions', 'Executions'], ['/knowledge/x', 'Knowledge'], ['/mcp', 'MCP servers'],
		['/prompts', 'Prompts'], ['/summary-prompts', 'Prompts'], ['/members', 'Members'], ['/users', 'Users'], ['/roles', 'Roles'],
		['/models', 'AI providers & models'], ['/execution-profiles', 'Code execution'], ['/ssh-connections', 'SSH connections'],
		['/apps', 'Apps'], ['/memory', 'Intelligence'], ['/skills', 'Skills'], ['/ssh', 'SSH execution'], ['/nowhere', 'HufAI'],
	])('%s -> %s', (path, title) => {
		expect(getPageTitle(path)).toBe(title);
	});
});

describe('SkipLink', () => {
	it('points at the main landmark and is hidden until focused', () => {
		render(<SkipLink />);
		const a = screen.getByRole('link', { name: 'Skip to main content' });
		expect(a).toHaveAttribute('href', `#${MAIN_ID}`);
		expect(a.classList.contains('sr-only')).toBe(true);
	});
	it('moves focus to main without changing the URL hash', () => {
		render(<><SkipLink /><Harness /></>);
		const ev = fireEvent.click(screen.getByRole('link', { name: 'Skip to main content' }));
		expect(ev).toBe(false); // default prevented
		expect(document.activeElement).toBe(screen.getByRole('main'));
	});
	it('does nothing (and does not throw) when there is no main yet', () => {
		render(<SkipLink />);
		const ev = fireEvent.click(screen.getByRole('link', { name: 'Skip to main content' }));
		expect(ev).toBe(true); // browser default left alone
	});
});

describe('FallbackH1', () => {
	it('adds one visually hidden h1 with the given title when the page has none', async () => {
		render(<Harness title="Fallback title"><p>body</p></Harness>);
		const h = await screen.findByRole('heading', { level: 1 });
		expect(h).toHaveTextContent('Fallback title');
		expect(h.className).toContain('sr-only');
	});
	it('stays out of the way when the page already has an h1', () => {
		render(<Harness><h1>Own</h1></Harness>);
		expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
		expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Own');
	});
	it('reacts to an h1 arriving or leaving later, including nested ones', async () => {
		const { container } = render(<Harness><div id="slot" /></Harness>);
		await screen.findByRole('heading', { level: 1 });
		const slot = container.querySelector('#slot') as HTMLElement;
		const wrap = document.createElement('section');
		const own = document.createElement('h1');
		own.textContent = 'Late own';
		wrap.appendChild(own);
		await act(async () => { slot.appendChild(wrap); });
		await waitFor(() => expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1));
		expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Late own');
		await act(async () => { wrap.remove(); });
		await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Fallback title'));
	});
	it('stops observing on unmount', () => {
		const disconnect = vi.spyOn(MutationObserver.prototype, 'disconnect');
		const { unmount } = render(<Harness />);
		unmount();
		expect(disconnect).toHaveBeenCalled();
		disconnect.mockRestore();
	});
});

describe('shell wiring', () => {
	it('AppShellFrame: skip link first, one focusable main, fallback h1 from the document title', async () => {
		document.title = 'Huf runs';
		render(<AppShellFrame rail={<button>rail</button>} topbar={<span>bar</span>}><div>body</div></AppShellFrame>);
		const main = screen.getByRole('main');
		expect(main).toHaveAttribute('id', MAIN_ID);
		expect(main).toHaveAttribute('tabindex', '-1');
		expect(screen.getAllByRole('main')).toHaveLength(1);
		expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('Huf runs');
		const user = userEvent.setup();
		await user.tab();
		expect(document.activeElement).toBe(screen.getByRole('link', { name: 'Skip to main content' }));
		await user.keyboard('{Enter}');
		expect(document.activeElement).toBe(main);
	});
	it('AppShellFrame: falls back to "Huf" without a document title', async () => {
		document.title = '';
		render(<AppShellFrame rail={null}><div>body</div></AppShellFrame>);
		expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('Huf');
	});
	it('UnifiedLayout: main is the focus target and the h1 prefers the last breadcrumb', async () => {
		render(
			<MemoryRouter initialEntries={['/executions']}>
				<UnifiedLayout breadcrumbs={[{ label: 'Home', href: '/' }, { label: 'Run 7' }]}><div>body</div></UnifiedLayout>
			</MemoryRouter>,
		);
		const main = screen.getByRole('main');
		expect(main).toHaveAttribute('id', MAIN_ID);
		expect(main).toHaveAttribute('tabindex', '-1');
		const h1s = await screen.findAllByRole('heading', { level: 1 });
		expect(h1s.map((h) => h.textContent)).toContain('Run 7');
	});
	it('UnifiedLayout: h1 falls back to the route title, and the header shows the same title', async () => {
		render(<MemoryRouter initialEntries={['/knowledge/x']}><UnifiedLayout><div>body</div></UnifiedLayout></MemoryRouter>);
		const h = await screen.findAllByRole('heading', { level: 1 });
		expect(h.map((x) => x.textContent)).toContain('Knowledge');
		expect(screen.getAllByText('Knowledge').length).toBeGreaterThan(1); // header title + sr-only h1
	});
	it('WorkSurfaceFrame renders no landmark of its own', () => {
		render(<SidebarProvider><WorkSurfaceFrame title="T"><p>x</p></WorkSurfaceFrame></SidebarProvider>);
		expect(screen.queryByRole('main')).toBeNull();
	});
});
