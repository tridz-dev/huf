// @vitest-environment jsdom
import { MeetingStartProvider } from '@/components/meetings/MeetingStartProvider';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import MeetingsPage from './MeetingsPage';

const { setFilter } = vi.hoisted(() => ({ setFilter: vi.fn() }));

vi.mock('@/hooks/permissions/useResourceAccess', () => ({
  useResourceAccess: () => ({ canCreate: false }),
}));

vi.mock('@/hooks/useInfiniteScroll', () => ({
  useInfiniteScroll: () => ({
    items: [],
    hasMore: false,
    initialLoading: false,
    loadingMore: false,
    search: '',
    setSearch: vi.fn(),
    filters: {},
    setFilter,
    loadMore: vi.fn(),
    total: 0,
    error: null,
    reset: vi.fn(),
  }),
}));

vi.mock('@/hooks/useMeetingsOverviewSocket', () => ({
  useMeetingsOverviewSocket: () => ({ overview: new Map(), version: 0 }),
}));

vi.mock('@/services/meetingApi', () => ({
  beginMeetingRecording: vi.fn(),
  listMeetings: vi.fn(),
}));

vi.mock('@/layouts/PageFrame', () => ({
  PageFrame: ({ filters, children }: { filters: ReactNode; children: ReactNode }) => (
    <main>{filters}{children}</main>
  ),
}));

vi.mock('@/components/dashboard', async () => {
  const { FilterBar } = await import('@/components/dashboard/filters/FilterBar');
  return {
    FilterBar,
    GridView: () => null,
    LoadMoreButton: () => null,
    EmptyState: () => null,
  };
});

vi.mock('@/components/meetings/MeetingCard', () => ({ MeetingCard: () => null }));
vi.mock('@/components/meetings/MeetingStatusSummary', () => ({ MeetingStatusSummary: () => null }));

beforeEach(() => {
  vi.clearAllMocks();
  Object.assign(HTMLElement.prototype, {
    hasPointerCapture: () => false,
    setPointerCapture: () => undefined,
    releasePointerCapture: () => undefined,
    scrollIntoView: () => undefined,
  });
});

describe('MeetingsPage status filter', () => {
  it('sends the grouped Processing value when the user selects Processing', async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <MeetingStartProvider><MeetingsPage /></MeetingStartProvider>
      </MemoryRouter>,
    );

    await user.click(screen.getByRole('combobox', { name: 'Status: All' }));
    await user.click(await screen.findByRole('option', { name: 'Processing' }));

    expect(setFilter).toHaveBeenCalledWith('status', 'Processing');
  });
});
