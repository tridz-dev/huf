// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { FlowCard as FlowCardData } from '@/services/flow/flowCardsApi';
import { FlowListPage } from './FlowListPage';

const mocks = vi.hoisted(() => ({
  cloneFlow: vi.fn(),
  permissions: { canCreate: false, canManage: false },
  listFlowCards: vi.fn(),
  listFlowCategories: vi.fn(),
  setActiveFlow: vi.fn(),
  deleteFlow: vi.fn(),
  toastError: vi.fn(),
}));

vi.mock('../services/flow/flowCardsApi', () => ({
  listFlowCards: mocks.listFlowCards,
  listFlowCategories: mocks.listFlowCategories,
  cloneFlow: mocks.cloneFlow,
}));

vi.mock('../contexts/FlowContext', () => ({
  useFlowContext: () => ({ setActiveFlow: mocks.setActiveFlow, deleteFlow: mocks.deleteFlow }),
}));

vi.mock('@/hooks/flow/useFlowPermissions', () => ({
  useFlowPermissions: () => mocks.permissions,
}));

vi.mock('@/contexts/PermissionsContext', () => ({
  usePermissions: () => ({ hasCapability: () => true, isLoading: false }),
}));
vi.mock('@/lib/toast', () => ({
  toast: { error: mocks.toastError, success: vi.fn(), info: vi.fn() },
}));

vi.mock('../components/FlowsListHeaderActions', () => ({ FlowsListHeaderActions: () => null }));
vi.mock('../components/flow/RunFlowDialog', () => ({ RunFlowDialog: () => null }));
vi.mock('../components/modals/FlowSettingsModal', () => ({ FlowSettingsModal: () => null }));
vi.mock('../components/flow/list/DeleteFlowDialog', () => ({ DeleteFlowDialog: () => null }));
vi.mock('../components/flow/list/NewFlowDialog', () => ({ NewFlowDialog: () => null }));

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((done, fail) => { resolve = done; reject = fail; });
  return { promise, resolve, reject };
}

function card(id: string): FlowCardData {
  return {
    flow_id: id,
    flow_name: id,
    description: 'A fixture flow.',
    category: 'Sales',
    status: 'Draft',
    modified: null,
    trigger: { type: 'webhook' },
    steps: [],
    step_count: 0,
    last_run: null,
  };
}

function renderOnFlowsRoute() {
  return render(
    <MemoryRouter initialEntries={['/flows']}>
      <Routes>
        <Route path="/flows" element={<FlowListPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

afterEach(cleanup);

beforeEach(() => {
  vi.clearAllMocks();
  Object.assign(mocks.permissions, { canCreate: false, canManage: false });
  mocks.listFlowCategories.mockResolvedValue([]);
});

describe('FlowListPage query epoch', () => {
  it('ignores a deferred old-filter page after the new filtered first page', async () => {
    const user = userEvent.setup();
    const oldPage = deferred<{ items: FlowCardData[]; total: number }>();
    mocks.listFlowCards.mockImplementation((query = {}) => {
      if (query.search === 'new') return Promise.resolve({ items: [card('new-first')], total: 5 });
      if (query.start === 1) return oldPage.promise;
      return Promise.resolve({ items: [card('old-first')], total: 2 });
    });

    renderOnFlowsRoute();
    await screen.findByTestId('flow-list-item-old-first');
    await user.click(screen.getByRole('button', { name: /load more/i }));
    await waitFor(() => expect(mocks.listFlowCards).toHaveBeenCalledTimes(2));
    const oldPageQuery = mocks.listFlowCards.mock.calls[1][0];
    expect(oldPageQuery).toMatchObject({ start: 1, sort: 'recent', limit: 100 });
    expect(oldPageQuery.search).toBeUndefined();

    fireEvent.change(screen.getByRole('textbox', { name: /search flows/i }), { target: { value: 'new' } });
    await screen.findByTestId('flow-list-item-new-first');
    const newFirstQuery = mocks.listFlowCards.mock.calls.find(([query]) => query.search === 'new')?.[0];
    expect(newFirstQuery).toMatchObject({ search: 'new', sort: 'recent', limit: 100 });
    expect(newFirstQuery?.start).toBeUndefined();

    await act(async () => {
      oldPage.resolve({ items: [card('stale-old-page')], total: 101 });
      await oldPage.promise;
    });
    expect(screen.queryByTestId('flow-list-item-stale-old-page')).toBeNull();
    expect(screen.getByTestId('flow-list-item-new-first')).toBeInTheDocument();
    expect(screen.getByText('5 flows')).toBeInTheDocument();
  });

  it('refreshes the current filtered results when a duplicate started under the previous query finishes', async () => {
    const user = userEvent.setup();
    const duplicate = deferred<{ flow_id: string; flow_name: string; needs_setup: [] }>();
    Object.assign(mocks.permissions, { canCreate: true, canManage: true });
    mocks.cloneFlow.mockReturnValueOnce(duplicate.promise);
    let copied = false;
    mocks.listFlowCards.mockImplementation((query = {}) => {
      const items = query.search === 'new' ? [card('new-first')] : [card('old-first')];
      if (query.search === 'new' && copied) items.push(card('copy'));
      return Promise.resolve({ items, total: items.length });
    });

    renderOnFlowsRoute();
    await screen.findByTestId('flow-list-item-old-first');
    await user.click(screen.getByTestId('flow-card-menu'));
    await user.click(await screen.findByRole('menuitem', { name: 'Duplicate' }));
    expect(mocks.cloneFlow).toHaveBeenCalledWith('old-first');

    fireEvent.change(screen.getByRole('textbox', { name: /search flows/i }), { target: { value: 'new' } });
    await screen.findByTestId('flow-list-item-new-first');

    await act(async () => {
      copied = true;
      duplicate.resolve({ flow_id: 'copy', flow_name: 'Copy', needs_setup: [] });
      await duplicate.promise;
    });
    expect(screen.getByTestId('flow-list-item-new-first')).toBeInTheDocument();
    expect(screen.queryByTestId('flow-list-item-old-first')).toBeNull();
    expect(screen.getByTestId('flow-list-item-copy')).toBeInTheDocument();
    expect(screen.getByText('2 flows')).toBeInTheDocument();
    expect(mocks.listFlowCards).toHaveBeenLastCalledWith(expect.objectContaining({ search: 'new' }));
  });

  it('keeps current-query paging and deduplicates a repeated flow row', async () => {
    const user = userEvent.setup();
    mocks.listFlowCards.mockImplementation((query = {}) => {
      if (query.search === 'new' && query.start === 1) {
        return Promise.resolve({ items: [card('new-first'), card('new-next')], total: 2 });
      }
      if (query.search === 'new') return Promise.resolve({ items: [card('new-first')], total: 2 });
      return Promise.resolve({ items: [card('old-first')], total: 2 });
    });

    renderOnFlowsRoute();
    await screen.findByTestId('flow-list-item-old-first');
    fireEvent.change(screen.getByRole('textbox', { name: /search flows/i }), { target: { value: 'new' } });
    await screen.findByTestId('flow-list-item-new-first');
    await user.click(screen.getByRole('button', { name: /load more/i }));
    await screen.findByTestId('flow-list-item-new-next');

    const currentPageQuery = mocks.listFlowCards.mock.calls.find(([query]) => query.search === 'new' && query.start === 1)?.[0];
    expect(currentPageQuery).toMatchObject({ search: 'new', start: 1, sort: 'recent', limit: 100 });
    expect(screen.queryByTestId('flow-list-item-old-first')).toBeNull();
    expect(screen.getAllByTestId('flow-list-item-new-first')).toHaveLength(1);
    expect(screen.getByTestId('flow-list-item-new-next')).toBeInTheDocument();
  });

  it('ignores stale append rejection and finalization while a current page is pending', async () => {
    const user = userEvent.setup();
    const oldPage = deferred<{ items: FlowCardData[]; total: number }>();
    const newPage = deferred<{ items: FlowCardData[]; total: number }>();
    mocks.listFlowCards.mockImplementation((query = {}) => {
      if (query.search === 'new' && query.start === 1) return newPage.promise;
      if (query.search === 'new') return Promise.resolve({ items: [card('new-first')], total: 2 });
      if (query.start === 1) return oldPage.promise;
      return Promise.resolve({ items: [card('old-first')], total: 2 });
    });

    renderOnFlowsRoute();
    await screen.findByTestId('flow-list-item-old-first');
    await user.click(screen.getByRole('button', { name: /load more/i }));
    await waitFor(() => expect(mocks.listFlowCards).toHaveBeenCalledTimes(2));
    fireEvent.change(screen.getByRole('textbox', { name: /search flows/i }), { target: { value: 'new' } });
    await screen.findByTestId('flow-list-item-new-first');
    await user.click(screen.getByRole('button', { name: /load more/i }));
    await waitFor(() => expect(mocks.listFlowCards).toHaveBeenCalledTimes(4));
    expect(screen.getByRole('button', { name: /loading/i })).toBeDisabled();

    await act(async () => {
      oldPage.reject(new Error('old query failed'));
      await oldPage.promise.catch(() => undefined);
    });
    expect(mocks.toastError).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: /loading/i })).toBeDisabled();

    newPage.resolve({ items: [card('new-next')], total: 2 });
    await screen.findByTestId('flow-list-item-new-next');
  });

  it('ignores an old first-page response during the newer filter debounce', async () => {
    const oldFirstPage = deferred<{ items: FlowCardData[]; total: number }>();
    mocks.listFlowCards.mockImplementation((query = {}) => {
      if (query.search === 'old') return oldFirstPage.promise;
      if (query.search === 'new') return Promise.resolve({ items: [card('new-first')], total: 1 });
      return Promise.resolve({ items: [card('base-row')], total: 2 });
    });

    renderOnFlowsRoute();
    await screen.findByTestId('flow-list-item-base-row');
    const search = screen.getByRole('textbox', { name: /search flows/i });
    fireEvent.change(search, { target: { value: 'old' } });
    await waitFor(() => expect(mocks.listFlowCards.mock.calls.some(([query]) => query.search === 'old')).toBe(true));

    fireEvent.change(search, { target: { value: 'new' } });
    await act(async () => {
      oldFirstPage.resolve({ items: [card('old-response')], total: 1 });
      await oldFirstPage.promise;
    });
    expect(screen.getByTestId('flow-list-item-base-row')).toBeInTheDocument();
    expect(screen.queryByTestId('flow-list-item-old-response')).toBeNull();

    await screen.findByTestId('flow-list-item-new-first');
    expect(screen.queryByTestId('flow-list-item-old-response')).toBeNull();
  });

  it('keeps only the final result through rapid filters and does not invalidate a no-op value', async () => {
    const oldFirstPage = deferred<{ items: FlowCardData[]; total: number }>();
    mocks.listFlowCards.mockImplementation((query = {}) => {
      if (query.search === 'first') return oldFirstPage.promise;
      if (query.search === 'last') return Promise.resolve({ items: [card('last-result')], total: 1 });
      return Promise.resolve({ items: [card('base-row')], total: 2 });
    });

    renderOnFlowsRoute();
    await screen.findByTestId('flow-list-item-base-row');
    const search = screen.getByRole('textbox', { name: /search flows/i });
    fireEvent.change(search, { target: { value: 'first' } });
    await waitFor(() => expect(mocks.listFlowCards.mock.calls.some(([query]) => query.search === 'first')).toBe(true));

    fireEvent.change(search, { target: { value: 'middle' } });
    fireEvent.change(search, { target: { value: 'last' } });
    await screen.findByTestId('flow-list-item-last-result');
    expect(mocks.listFlowCards.mock.calls.some(([query]) => query.search === 'middle')).toBe(false);
    const callCount = mocks.listFlowCards.mock.calls.length;

    fireEvent.change(search, { target: { value: 'last' } });
    expect(mocks.listFlowCards).toHaveBeenCalledTimes(callCount);
    await act(async () => {
      oldFirstPage.resolve({ items: [card('first-result')], total: 1 });
      await oldFirstPage.promise;
    });
    expect(screen.getByTestId('flow-list-item-last-result')).toBeInTheDocument();
    expect(screen.queryByTestId('flow-list-item-first-result')).toBeNull();
  });

  it('reloads the settled query when a rapid change returns to its prior value', async () => {
    mocks.listFlowCards.mockImplementation((query = {}) => {
      if (query.search === 'alpha') return Promise.resolve({ items: [card('alpha-first')], total: 2 });
      if (query.search === 'beta') return Promise.resolve({ items: [card('beta-first')], total: 2 });
      return Promise.resolve({ items: [card('base-row')], total: 2 });
    });

    renderOnFlowsRoute();
    await screen.findByTestId('flow-list-item-base-row');
    const search = screen.getByRole('textbox', { name: /search flows/i });
    fireEvent.change(search, { target: { value: 'alpha' } });
    await screen.findByTestId('flow-list-item-alpha-first');
    await waitFor(() => expect(mocks.listFlowCards).toHaveBeenCalledTimes(2));

    fireEvent.change(search, { target: { value: 'beta' } });
    fireEvent.change(search, { target: { value: 'alpha' } });

    await waitFor(() => expect(mocks.listFlowCards).toHaveBeenCalledTimes(3), { timeout: 1000 });
    expect(mocks.listFlowCards.mock.calls[2][0]).toMatchObject({ search: 'alpha', sort: 'recent', limit: 100 });
    expect(screen.queryByTestId('flow-list-item-beta-first')).toBeNull();
    expect(screen.getByRole('button', { name: /load more/i })).toBeInTheDocument();
  });

  it('prevents same-page duplicate requests during rapid activation', async () => {
    const firstPage = deferred<{ items: FlowCardData[]; total: number }>();
    mocks.listFlowCards.mockImplementation((query = {}) => {
      if (query.start === 1) return firstPage.promise;
      return Promise.resolve({ items: [card('first')], total: 2 });
    });

    renderOnFlowsRoute();
    await screen.findByTestId('flow-list-item-first');
    const button = screen.getByRole('button', { name: /load more/i });
    act(() => {
      button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    await waitFor(() => expect(mocks.listFlowCards).toHaveBeenCalledTimes(2));
    expect(mocks.listFlowCards.mock.calls[1][0]).toMatchObject({ start: 1, limit: 100 });

    firstPage.resolve({ items: [card('first'), card('next')], total: 2 });
    await screen.findByTestId('flow-list-item-next');
    expect(mocks.listFlowCards).toHaveBeenCalledTimes(2);
    expect(screen.getAllByTestId('flow-list-item-first')).toHaveLength(1);
  });
});
