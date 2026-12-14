// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const api = vi.hoisted(() => ({ getHufRechargeLink: vi.fn() }));
vi.mock('@/services/hufInferenceApi', async (orig) => ({
  ...(await orig<typeof import('@/services/hufInferenceApi')>()),
  ...api,
}));

import { ChatErrorCard } from './ChatErrorCard';

const WALLET = 'Your HUF Inference balance is used up. Recharge $10 and continue where you left off.';

describe('ChatErrorCard empty wallet', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getHufRechargeLink.mockResolvedValue({ url: 'https://pay.example/r' });
  });

  it('shows a Recharge button that opens checkout in a new tab', async () => {
    const open = vi.spyOn(window, 'open').mockReturnValue(null);
    render(<ChatErrorCard error={WALLET} />);
    expect(screen.getByText(WALLET)).toBeTruthy();
    await userEvent.click(screen.getByRole('button', { name: 'Recharge $10' }));
    await waitFor(() => expect(open).toHaveBeenCalledWith('https://pay.example/r', '_blank', 'noopener,noreferrer'));
    expect(api.getHufRechargeLink).toHaveBeenCalledWith(10);
  });

  it('has no Recharge button for other failures', () => {
    render(<ChatErrorCard error="OpenAI is rate-limiting requests" />);
    expect(screen.queryByRole('button', { name: /Recharge/ })).toBeNull();
  });
});
