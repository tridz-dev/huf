// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

vi.mock('@/services/channels/secretsApi', () => ({ stashSecret: vi.fn() }));
import { HubAskUser, type AskUserPayload } from './HubAskUser';

afterEach(cleanup);

const payload: AskUserPayload = {
  question: 'Which time zone?',
  kind: 'single_choice',
  options: [{ label: 'Asia/Kolkata' }, { label: 'UTC' }],
};

describe('single-choice ask_user card', () => {
  it('sends the answer on the first Submit click', () => {
    const onSubmit = vi.fn();
    render(<HubAskUser payload={payload} onSubmit={onSubmit} />);
    fireEvent.click(screen.getByText('UTC'));
    fireEvent.click(screen.getByRole('button', { name: 'Submit' }));
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit).toHaveBeenCalledWith('UTC');
  });

  it('keeps the chosen option when the parent re-renders with a new payload object', () => {
    const onSubmit = vi.fn();
    const { rerender } = render(<HubAskUser payload={payload} onSubmit={onSubmit} />);
    fireEvent.click(screen.getByText('UTC'));
    rerender(<HubAskUser payload={{ ...payload }} onSubmit={onSubmit} />);
    fireEvent.click(screen.getByRole('button', { name: 'Submit' }));
    expect(onSubmit).toHaveBeenCalledWith('UTC');
  });

  it('keeps the option chosen when it is clicked twice', () => {
    const onSubmit = vi.fn();
    render(<HubAskUser payload={payload} onSubmit={onSubmit} />);
    fireEvent.click(screen.getByText('UTC'));
    fireEvent.click(screen.getByText('UTC'));
    fireEvent.click(screen.getByRole('button', { name: 'Submit' }));
    expect(onSubmit).toHaveBeenCalledWith('UTC');
  });
});
