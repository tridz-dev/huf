// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const { listMeetings, getMeetingStatusCounts, beginMeetingRecording, deleteMeeting } = vi.hoisted(() => ({
  listMeetings: vi.fn(),
  getMeetingStatusCounts: vi.fn(),
  beginMeetingRecording: vi.fn(),
  deleteMeeting: vi.fn(),
}));

vi.mock('@/services/meetingApi', () => ({
  listMeetings,
  getMeetingStatusCounts,
  beginMeetingRecording,
  deleteMeeting,
}));

vi.mock('@/hooks/permissions/useResourceAccess', () => ({
  useResourceAccess: () => ({ canCreate: false, canDelete: false }),
}));

vi.mock('@/hooks/useMeetingsOverviewSocket', () => ({
  useMeetingsOverviewSocket: () => ({ overview: new Map(), version: 0 }),
}));

import { MeetingStartProvider } from '@/components/meetings/MeetingStartProvider';
import MeetingsPage from './MeetingsPage';

const firstMeeting = {
  name: 'MEET-001',
  title: 'Earlier meeting',
  status: 'Completed',
  started_at: '2026-12-01T10:00:00Z',
};
const secondMeeting = {
  name: 'MEET-002',
  title: 'Later meeting',
  status: 'Completed',
  started_at: '2026-12-01T11:00:00Z',
};

function renderMeetingsRoute() {
  return render(
    <MemoryRouter initialEntries={['/meetings']}>
      <Routes>
        <Route path="/meetings" element={<MeetingStartProvider><MeetingsPage /></MeetingStartProvider>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  getMeetingStatusCounts.mockResolvedValue({});
});

describe('MeetingsPage pagination recovery', () => {
  it('keeps rows and retries the same page after a transient second-page rejection', async () => {
    listMeetings
      .mockResolvedValueOnce({ meetings: [firstMeeting], has_more: true })
      .mockRejectedValueOnce(new Error('temporary page two failure'));
    const user = userEvent.setup();
    renderMeetingsRoute();

    expect(await screen.findByText('Earlier meeting')).toBeInTheDocument();
    await waitFor(() => expect(listMeetings).toHaveBeenCalledTimes(1));
    expect(listMeetings).toHaveBeenNthCalledWith(1, {
      start: 0,
      limit: 20,
      search: undefined,
      status: undefined,
    });

    await user.click(screen.getByRole('button', { name: 'Load More' }));
    await waitFor(() => expect(listMeetings).toHaveBeenCalledTimes(2));
    expect(listMeetings).toHaveBeenNthCalledWith(2, {
      start: 20,
      limit: 20,
      search: undefined,
      status: undefined,
    });

    expect(await screen.findByText('Failed to load meetings')).toBeInTheDocument();
    expect(screen.getByText('Earlier meeting')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load More' })).toBeNull();
    const retry = screen.getByRole('button', { name: 'Retry' });

    let releaseRetry!: () => void;
    listMeetings.mockImplementationOnce(() => new Promise((resolve) => {
      releaseRetry = () => resolve({ meetings: [secondMeeting], has_more: false });
    }));
    await user.click(retry);
    await waitFor(() => expect(listMeetings).toHaveBeenCalledTimes(3));
    expect(listMeetings).toHaveBeenNthCalledWith(3, {
      start: 20,
      limit: 20,
      search: undefined,
      status: undefined,
    });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Loading...' })).toBeDisabled());
    expect(screen.getByText('Failed to load meetings')).toBeInTheDocument();
    await act(async () => {
      releaseRetry();
    });
    expect(await screen.findByText('Later meeting')).toBeInTheDocument();
    expect(screen.getByText('Earlier meeting')).toBeInTheDocument();
    expect(screen.getAllByText('Earlier meeting')).toHaveLength(1);
    expect(screen.queryByText('Failed to load meetings')).toBeNull();
    expect(screen.getByText('No more meetings to load')).toBeInTheDocument();
  });

  it('clears an append retry as soon as the search changes', async () => {
    listMeetings
      .mockResolvedValueOnce({ meetings: [firstMeeting], has_more: true })
      .mockRejectedValueOnce(new Error('temporary page two failure'))
      .mockResolvedValueOnce({ meetings: [secondMeeting], has_more: false });
    const user = userEvent.setup();
    renderMeetingsRoute();

    await screen.findByText('Earlier meeting');
    await user.click(screen.getByRole('button', { name: 'Load More' }));
    await screen.findByRole('button', { name: 'Retry' });

    fireEvent.change(screen.getByPlaceholderText('Search meetings...'), { target: { value: 'Later' } });
    expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull();
    expect(listMeetings).toHaveBeenCalledTimes(2);
    expect(await screen.findByText('Later meeting')).toBeInTheDocument();
    expect(listMeetings).toHaveBeenNthCalledWith(3, expect.objectContaining({ start: 0, search: 'Later' }));
    expect(screen.queryByText('Earlier meeting')).toBeNull();
  });

  it('appends a successful second page without duplicating the first row', async () => {
    listMeetings
      .mockResolvedValueOnce({ meetings: [firstMeeting], has_more: true })
      .mockResolvedValueOnce({ meetings: [secondMeeting], has_more: false });
    const user = userEvent.setup();
    renderMeetingsRoute();

    expect(await screen.findByText('Earlier meeting')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Load More' }));
    expect(await screen.findByText('Later meeting')).toBeInTheDocument();
    expect(screen.getByText('Earlier meeting')).toBeInTheDocument();
    expect(screen.getAllByText('Earlier meeting')).toHaveLength(1);
    expect(screen.getByText('No more meetings to load')).toBeInTheDocument();
    expect(listMeetings).toHaveBeenNthCalledWith(2, {
      start: 20,
      limit: 20,
      search: undefined,
      status: undefined,
    });
  });

  it('shows first-page error without append retry controls', async () => {
    listMeetings.mockRejectedValueOnce(new Error('initial list unavailable'));
    renderMeetingsRoute();

    expect(await screen.findByText('Failed to load meetings')).toBeInTheDocument();
    expect(screen.getByText('initial list unavailable')).toBeInTheDocument();
    expect(screen.getByText('No meetings yet')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load More' })).toBeNull();
    expect(screen.queryByRole('button', { name: /retry/i })).toBeNull();
    expect(listMeetings).toHaveBeenCalledTimes(1);
  });
});
