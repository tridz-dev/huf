// @vitest-environment jsdom
import { MeetingStartProvider } from '@/components/meetings/MeetingStartProvider';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { beginMeetingRecording, listMeetings } from '@/services/meetingApi';
import MeetingsPage from '@/pages/MeetingsPage';
import { MeetingsHeaderActions } from './MeetingsHeaderActions';

vi.mock('@/hooks/permissions/useResourceAccess', () => ({
  useResourceAccess: () => ({ canCreate: true }),
}));
vi.mock('@/services/meetingApi', () => ({ beginMeetingRecording: vi.fn(), listMeetings: vi.fn() }));
vi.mock('@/hooks/useMeetingsOverviewSocket', () => ({
  useMeetingsOverviewSocket: () => ({ overview: new Map(), version: 0 }),
}));

function renderActions() {
  render(<MemoryRouter><MeetingStartProvider><MeetingsHeaderActions /></MeetingStartProvider></MemoryRouter>);
}

describe('Meetings header actions', () => {
  beforeEach(() => vi.resetAllMocks());
  afterEach(cleanup);

  it('clears all optional details after cancellation', () => {
    renderActions();
    const opener = screen.getByRole('button', { name: 'New meeting with details' });
    fireEvent.click(opener);
    for (const label of ['Title', 'Description', 'Participants']) {
      fireEvent.change(screen.getByLabelText(label), { target: { value: 'cancelled draft' } });
    }
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    fireEvent.click(opener);
    for (const label of ['Title', 'Description', 'Participants']) {
      expect((screen.getByLabelText(label) as HTMLInputElement).value).toBe('');
    }
    expect(beginMeetingRecording).not.toHaveBeenCalled();
  });

  it('blocks a competing details start while Quick Start is pending and restores the action after failure', async () => {
    let rejectStart!: (error: Error) => void;
    vi.mocked(beginMeetingRecording).mockReturnValueOnce(new Promise((_, reject) => {
      rejectStart = reject;
    }));
    renderActions();
    const opener = screen.getByRole('button', { name: 'New meeting with details' }) as HTMLButtonElement;
    fireEvent.click(screen.getByRole('button', { name: 'Quick start' }));
    expect(opener.disabled).toBe(true);
    fireEvent.click(opener);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(beginMeetingRecording).toHaveBeenCalledTimes(1);
    rejectStart(new Error('Synthetic recording failure'));
    await waitFor(() => expect(opener.disabled).toBe(false));
    fireEvent.click(opener);
    expect(screen.getByRole('dialog')).toBeTruthy();
  });
  it('shares the start guard with the empty-state action', async () => {
    vi.mocked(listMeetings).mockResolvedValue({ meetings: [], has_more: false } as Awaited<ReturnType<typeof listMeetings>>);
    let rejectStart!: (error: Error) => void;
    vi.mocked(beginMeetingRecording).mockReturnValueOnce(new Promise((_, reject) => {
      rejectStart = reject;
    }));
    render(<MemoryRouter><MeetingStartProvider><MeetingsHeaderActions /><MeetingsPage /></MeetingStartProvider></MemoryRouter>);
    await waitFor(() => expect(screen.getAllByRole('button', { name: 'Quick start', exact: true })).toHaveLength(2));
    const [header, empty] = screen.getAllByRole('button', { name: 'Quick start', exact: true });
    fireEvent.click(empty);
    expect((header as HTMLButtonElement).disabled).toBe(true);
    expect((empty as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(header);
    expect(beginMeetingRecording).toHaveBeenCalledTimes(1);
    rejectStart(new Error('Synthetic recording failure'));
    await waitFor(() => expect((empty as HTMLButtonElement).disabled).toBe(false));
  });

});
