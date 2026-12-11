// @vitest-environment jsdom
import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createPaymentLink, getOrder } from '@/services/channels/commerceApi';
import { OrderDrawer } from './OrderDrawer';

vi.mock('@/services/channels/commerceApi', () => ({
  createPaymentLink: vi.fn(),
  getOrder: vi.fn(),
}));

type LinkResult = Awaited<ReturnType<typeof createPaymentLink>>;

function deferLink() {
  let finish!: (value: LinkResult) => void;
  vi.mocked(createPaymentLink).mockImplementationOnce(() => new Promise((resolve) => {
    finish = resolve;
  }));
  return (url: string) => finish({ ok: true, data: { success: true, url } });
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(getOrder).mockImplementation(async (name) => ({
    ok: true,
    data: { name, total: name === 'A' ? 10 : 20, currency: 'INR', status: 'Draft' },
  }));
});

describe('OrderDrawer selection', () => {
  it('keeps a previous link result out of the newly selected order', async () => {
    const finishPrevious = deferLink();
    const onChanged = vi.fn();
    const onClose = vi.fn();
    const { rerender } = render(<OrderDrawer name="A" onClose={onClose} onChanged={onChanged} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Create payment link' }));
    rerender(<OrderDrawer name="B" onClose={onClose} onChanged={onChanged} />);
    await screen.findByText('Total INR 20');

    await act(async () => finishPrevious('https://example.test/previous'));

    expect(screen.queryByRole('link', { name: 'https://example.test/previous' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Create payment link' })).toBeEnabled();
    expect(onChanged).not.toHaveBeenCalled();
  });

  it('keeps the current check busy until its own link arrives', async () => {
    const finishPrevious = deferLink();
    const finishCurrent = deferLink();
    const onChanged = vi.fn();
    const onClose = vi.fn();
    const { rerender } = render(<OrderDrawer name="A" onClose={onClose} onChanged={onChanged} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Create payment link' }));
    rerender(<OrderDrawer name="B" onClose={onClose} onChanged={onChanged} />);
    await screen.findByText('Total INR 20');
    const button = screen.getByRole('button', { name: 'Create payment link' });
    expect(button).toBeEnabled();
    fireEvent.click(button);

    await act(async () => finishPrevious('https://example.test/previous'));

    expect(button).toBeDisabled();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'https://example.test/previous' })).not.toBeInTheDocument();
    expect(onChanged).not.toHaveBeenCalled();
    await act(async () => finishCurrent('https://example.test/current'));
    expect(screen.getByRole('link', { name: 'https://example.test/current' })).toBeInTheDocument();
    expect(onChanged).toHaveBeenCalledTimes(1);
  });

  it('keeps the current request busy when a prior opening of the same order rejects', async () => {
    let rejectPrevious!: (reason: Error) => void;
    vi.mocked(createPaymentLink).mockImplementationOnce(() => new Promise((_resolve, reject) => {
      rejectPrevious = reject;
    }));
    const finishCurrent = deferLink();
    const onChanged = vi.fn();
    const onClose = vi.fn();
    const { rerender } = render(<OrderDrawer name="A" onClose={onClose} onChanged={onChanged} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Create payment link' }));
    rerender(<OrderDrawer name={null} onClose={onClose} onChanged={onChanged} />);
    rerender(<OrderDrawer name="A" onClose={onClose} onChanged={onChanged} />);
    const button = await screen.findByRole('button', { name: 'Create payment link' });
    fireEvent.click(button);

    await act(async () => rejectPrevious(new Error('Obsolete payment link failure')));

    expect(button).toBeDisabled();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(onChanged).not.toHaveBeenCalled();

    await act(async () => finishCurrent('https://example.test/current'));

    expect(screen.getByRole('link', { name: 'https://example.test/current' })).toBeInTheDocument();
    expect(onChanged).toHaveBeenCalledTimes(1);
  });

  it('shows an error and restores the action on a current rejection', async () => {
    vi.mocked(createPaymentLink).mockRejectedValueOnce(new Error('Link request failed'));
    render(<OrderDrawer name="A" onClose={vi.fn()} />);
    const button = await screen.findByRole('button', { name: 'Create payment link' });
    fireEvent.click(button);

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not create the payment link.');
    expect(button).toBeEnabled();
  });
});
