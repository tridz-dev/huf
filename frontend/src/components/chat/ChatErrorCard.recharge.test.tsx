// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const dialog = vi.hoisted(() => vi.fn());
vi.mock('@/components/hufInference/WalletSetupDialog', () => ({
  WalletSetupDialog: (p: { open: boolean; mode: string; initialAmount?: number }) => {
    dialog(p);
    return p.open ? <div role="dialog">wallet dialog {p.mode} {p.initialAmount}</div> : null;
  },
}));

import { ChatErrorCard } from './ChatErrorCard';

const WALLET = 'Your HUF Wallet is empty. Add credit and continue where you left off.';

describe('ChatErrorCard empty wallet', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('shows a Recharge button that opens the top-up dialog', async () => {
    render(<ChatErrorCard error={WALLET} />);
    expect(screen.getByText('Add credit to continue')).toBeTruthy();
    expect(screen.queryByRole('dialog')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Add $10 credit' }));
    expect(screen.getByRole('dialog').textContent).toContain('wallet dialog topup 10');
  });

  it('has no Recharge button for other failures', () => {
    render(<ChatErrorCard error="OpenAI is rate-limiting requests" />);
    expect(screen.queryByRole('button', { name: /Recharge/ })).toBeNull();
  });
});
