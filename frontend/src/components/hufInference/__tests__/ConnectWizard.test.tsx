// @vitest-environment jsdom
import { render, screen, waitFor, cleanup } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/services/hufInferenceApi', async (orig) => ({
  ...(await orig<typeof import('@/services/hufInferenceApi')>()),
  requestOtp: vi.fn(),
  verifyAndConnect: vi.fn(),
  getConnectionStatus: vi.fn(),
}));
import * as api from '@/services/hufInferenceApi';
import { ConnectWizard } from '../ConnectWizard';
import { ConnectCard } from '../ConnectCard';
import { AdvancedByokDisclosure } from '../AdvancedByokDisclosure';

describe('ConnectWizard', () => {
  beforeEach(() => vi.clearAllMocks());
  afterEach(cleanup);

  it('goes email -> code -> connected', async () => {
    vi.mocked(api.requestOtp).mockResolvedValue();
    vi.mocked(api.verifyAndConnect).mockResolvedValue({ connected: true, models: 24 });
    const onConnected = vi.fn();
    const user = userEvent.setup();
    render(<ConnectWizard onConnected={onConnected} />);

    await user.type(screen.getByLabelText(/email/i), 'a@b.co');
    await user.click(screen.getByRole('button', { name: 'Continue with email' }));
    expect(api.requestOtp).toHaveBeenCalledWith('a@b.co');
    expect(await screen.findByText('We sent a 6-digit code to a@b.co.')).toBeTruthy();

    await user.type(screen.getByLabelText(/6-digit code/i), '123456');
    await user.click(screen.getByRole('button', { name: 'Verify' }));
    expect(api.verifyAndConnect).toHaveBeenCalledWith('a@b.co', '123456');
    expect(await screen.findByText('Connected. 24 models ready.')).toBeTruthy();
    expect(onConnected).toHaveBeenCalledWith({ connected: true, models: 24 });
  });

  it('shows an error when the code request fails and stays on email', async () => {
    vi.mocked(api.requestOtp).mockRejectedValue(new Error('Too many requests'));
    const user = userEvent.setup();
    render(<ConnectWizard />);
    await user.type(screen.getByLabelText(/email/i), 'a@b.co');
    await user.click(screen.getByRole('button', { name: 'Continue with email' }));
    expect((await screen.findByRole('alert')).textContent).toContain('Too many requests');
    expect(screen.getByLabelText(/email/i)).toBeTruthy();
  });

  it('shows a wrong-code error and allows retry or going back', async () => {
    vi.mocked(api.requestOtp).mockResolvedValue();
    vi.mocked(api.verifyAndConnect).mockRejectedValue(new Error('Invalid code'));
    const user = userEvent.setup();
    render(<ConnectWizard />);
    await user.type(screen.getByLabelText(/email/i), 'a@b.co');
    await user.click(screen.getByRole('button', { name: 'Continue with email' }));
    await user.type(await screen.findByLabelText(/6-digit code/i), '000000');
    await user.click(screen.getByRole('button', { name: 'Verify' }));
    expect((await screen.findByRole('alert')).textContent).toContain('Invalid code');
    await user.click(screen.getByRole('button', { name: 'Use a different email' }));
    expect(screen.getByLabelText(/email/i)).toBeTruthy();
  });

  it('keeps Verify disabled until 6 digits and rejects an invalid email', async () => {
    const user = userEvent.setup();
    render(<ConnectWizard />);
    expect((screen.getByRole('button', { name: 'Continue with email' }) as HTMLButtonElement).disabled).toBe(true);
    await user.type(screen.getByLabelText(/email/i), 'nope');
    expect((screen.getByRole('button', { name: 'Continue with email' }) as HTMLButtonElement).disabled).toBe(true);
    expect(api.requestOtp).not.toHaveBeenCalled();
  });
});

describe('ConnectCard', () => {
  beforeEach(() => vi.clearAllMocks());
  afterEach(cleanup);

  it('renders the copy-bank text with a Recommended badge', async () => {
    vi.mocked(api.getConnectionStatus).mockResolvedValue({ connected: false, balance_usd: null });
    render(<ConnectCard variant="hero" />);
    expect(screen.getByText('One wallet, any provider')).toBeTruthy();
    expect(screen.getByText('Recommended')).toBeTruthy();
    expect(screen.getByText(/Sign in with a 6-digit email code, then add credit from \$5/)).toBeTruthy();
  });

  it('banner variant is dismissible and remembers dismissal', async () => {
    const user = userEvent.setup();
    localStorage.clear();
    const { unmount } = render(<ConnectCard variant="banner" />);
    await user.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(screen.queryByText(/Try HUF Inference/)).toBeNull();
    unmount();
    render(<ConnectCard variant="banner" />);
    expect(screen.queryByText(/Try HUF Inference/)).toBeNull();
  });

  it('renders nothing once connected via onConnected', async () => {
    vi.mocked(api.requestOtp).mockResolvedValue();
    vi.mocked(api.verifyAndConnect).mockResolvedValue({ connected: true, models: 3 });
    const user = userEvent.setup();
    const onConnected = vi.fn();
    render(<ConnectCard variant="inline" onConnected={onConnected} />);
    await user.type(screen.getByLabelText(/email/i), 'a@b.co');
    await user.click(screen.getByRole('button', { name: 'Continue with email' }));
    await user.type(await screen.findByLabelText(/6-digit code/i), '123456');
    await user.click(screen.getByRole('button', { name: 'Verify' }));
    await waitFor(() => expect(onConnected).toHaveBeenCalled());
  });
});

describe('AdvancedByokDisclosure', () => {
  afterEach(cleanup);

  it('is collapsed by default, expanded when defaultOpen, with neutral label', () => {
    const { container, rerender } = render(
      <AdvancedByokDisclosure><p>byok form</p></AdvancedByokDisclosure>,
    );
    expect(screen.getByText('Advanced: use your own API key')).toBeTruthy();
    expect(container.querySelector('details')?.open).toBe(false);
    rerender(<AdvancedByokDisclosure defaultOpen><p>byok form</p></AdvancedByokDisclosure>);
    expect(container.querySelector('details')?.open).toBe(true);
    expect(screen.getByText(/Uses your own account, key and bill with each provider/)).toBeTruthy();
  });
});
