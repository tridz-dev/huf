// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const toast = vi.hoisted(() => ({ error: vi.fn(), info: vi.fn(), success: vi.fn() }));
vi.mock('sonner', () => ({ toast }));
vi.mock('@/services/consoleApi', () => ({ improvePrompt: vi.fn() }));

import { improvePrompt } from '@/services/consoleApi';
import { PromptPanel } from './PromptPanel';
import { emptyPlaygroundConfig, type PlaygroundConfig } from './types';

function Harness({ initial, onDraft = vi.fn(), generating = false }: {
  initial?: Partial<PlaygroundConfig>;
  onDraft?: () => void;
  generating?: boolean;
}) {
  const [config, setConfig] = useState<PlaygroundConfig>({ ...emptyPlaygroundConfig(), ...initial });
  return <PromptPanel config={config} onConfigChange={setConfig} onDraft={onDraft} generating={generating} />;
}

const promptBox = () => screen.getByPlaceholderText(/Type a prompt/) as HTMLTextAreaElement;

beforeEach(() => {
  vi.mocked(improvePrompt).mockReset();
  Object.values(toast).forEach((fn) => fn.mockReset());
});

describe('PromptPanel', () => {
  it('propagates typing to the config', () => {
    render(<Harness />);
    fireEvent.change(promptBox(), { target: { value: 'hello' } });
    expect(promptBox().value).toBe('hello');
  });

  it('calls onDraft and disables Draft while generating', () => {
    const onDraft = vi.fn();
    const { rerender } = render(<PromptPanel config={emptyPlaygroundConfig()} onConfigChange={vi.fn()} onDraft={onDraft} generating={false} />);
    fireEvent.click(screen.getByRole('button', { name: 'Draft prompt' }));
    expect(onDraft).toHaveBeenCalledTimes(1);
    rerender(<PromptPanel config={emptyPlaygroundConfig()} onConfigChange={vi.fn()} onDraft={onDraft} generating />);
    expect(screen.getByRole('button', { name: 'Draft prompt' })).toBeDisabled();
  });

  it('refuses to improve an empty or whitespace prompt and shows an info toast', () => {
    render(<Harness initial={{ prompt: '   ' }} />);
    fireEvent.click(screen.getByRole('button', { name: 'Improve prompt' }));
    expect(improvePrompt).not.toHaveBeenCalled();
    expect(toast.info).toHaveBeenCalledWith(expect.stringMatching(/Write a prompt first/));
  });

  it('sends prompt/provider/model, shows a diff, and applies the improvement on Accept', async () => {
    vi.mocked(improvePrompt).mockResolvedValue({ prompt: 'Say hello politely' } as never);
    render(<Harness initial={{ prompt: 'Say hello', provider: 'OpenAI', model: 'gpt-x' }} />);
    fireEvent.click(screen.getByRole('button', { name: 'Improve prompt' }));
    expect(await screen.findByText('Improved')).toBeVisible();
    expect(improvePrompt).toHaveBeenCalledWith({ prompt_body: 'Say hello', provider: 'OpenAI', model: 'gpt-x' });
    expect(screen.getByText('Current')).toBeVisible();
    expect(screen.queryByPlaceholderText(/Type a prompt/)).toBeNull();
    // Improve is disabled while a suggestion is pending
    expect(screen.getByRole('button', { name: 'Improve prompt' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Accept' }));
    expect(promptBox().value).toBe('Say hello politely');
    expect(toast.success).toHaveBeenCalledWith('Improved prompt applied');
    expect(screen.queryByText('Improved')).toBeNull();
  });

  it('omits empty provider/model from the improve request', async () => {
    vi.mocked(improvePrompt).mockResolvedValue({ prompt: 'x' } as never);
    render(<Harness initial={{ prompt: 'p' }} />);
    fireEvent.click(screen.getByRole('button', { name: 'Improve prompt' }));
    await waitFor(() => expect(improvePrompt).toHaveBeenCalled());
    expect(improvePrompt).toHaveBeenCalledWith({ prompt_body: 'p', provider: undefined, model: undefined });
  });

  it('keeps the original prompt when the improvement is discarded', async () => {
    vi.mocked(improvePrompt).mockResolvedValue({ prompt: 'better' } as never);
    render(<Harness initial={{ prompt: 'original' }} />);
    fireEvent.click(screen.getByRole('button', { name: 'Improve prompt' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Discard' }));
    expect(promptBox().value).toBe('original');
    expect(toast.success).not.toHaveBeenCalled();
  });

  it('leaves the prompt unchanged and re-enables Improve when improvePrompt rejects', async () => {
    vi.mocked(improvePrompt).mockRejectedValue(new Error('provider down'));
    render(<Harness initial={{ prompt: 'original' }} />);
    const btn = screen.getByRole('button', { name: 'Improve prompt' });
    fireEvent.click(btn);
    await waitFor(() => expect(improvePrompt).toHaveBeenCalled());
    await waitFor(() => expect(btn).toBeEnabled());
    expect(promptBox().value).toBe('original');
    expect(screen.queryByText('Improved')).toBeNull();
    // The service owns the error toast; the panel must not throw or double-toast.
    expect(toast.error).not.toHaveBeenCalled();
  });

  it('disables Improve while a request is in flight', async () => {
    let resolve!: (v: { prompt: string }) => void;
    vi.mocked(improvePrompt).mockReturnValue(new Promise((r) => { resolve = r as never; }) as never);
    render(<Harness initial={{ prompt: 'p' }} />);
    fireEvent.click(screen.getByRole('button', { name: 'Improve prompt' }));
    expect(screen.getByRole('button', { name: 'Improve prompt' })).toBeDisabled();
    resolve({ prompt: 'q' });
    expect(await screen.findByText('Improved')).toBeVisible();
  });

  describe('evaluation criteria disclosure', () => {
    it('is collapsed when empty and toggles open', () => {
      render(<Harness />);
      const toggle = screen.getByRole('button', { name: /Evaluation criteria/ });
      expect(toggle).toHaveAttribute('aria-expanded', 'false');
      expect(screen.queryByPlaceholderText(/good response/)).toBeNull();
      fireEvent.click(toggle);
      expect(toggle).toHaveAttribute('aria-expanded', 'true');
      fireEvent.change(screen.getByPlaceholderText(/good response/), { target: { value: 'be nice' } });
      expect((screen.getByPlaceholderText(/good response/) as HTMLTextAreaElement).value).toBe('be nice');
    });

    it('starts expanded when criteria already exist', () => {
      render(<Harness initial={{ evaluationCriteria: 'must cite' }} />);
      expect(screen.getByRole('button', { name: /Evaluation criteria/ })).toHaveAttribute('aria-expanded', 'true');
    });

    it('auto-expands when criteria arrive from outside (restored entry)', () => {
      const props = { onConfigChange: vi.fn(), onDraft: vi.fn(), generating: false };
      const { rerender } = render(<PromptPanel config={emptyPlaygroundConfig()} {...props} />);
      const toggle = screen.getByRole('button', { name: /Evaluation criteria/ });
      expect(toggle).toHaveAttribute('aria-expanded', 'false');
      rerender(<PromptPanel config={{ ...emptyPlaygroundConfig(), evaluationCriteria: 'loaded' }} {...props} />);
      expect(toggle).toHaveAttribute('aria-expanded', 'true');
    });
  });
});
