// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { beginMeetingRecording } from '@/services/meetingApi';
import { MeetingsHeaderActions } from './MeetingsHeaderActions';

vi.mock('@/hooks/permissions/useResourceAccess', () => ({
  useResourceAccess: () => ({ canCreate: true }),
}));
vi.mock('@/services/meetingApi', () => ({ beginMeetingRecording: vi.fn() }));

function renderActions() {
  render(<MemoryRouter><MeetingsHeaderActions /></MemoryRouter>);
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
});
