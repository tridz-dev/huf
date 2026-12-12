// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { VariantFields } from './PlaygroundControls';
import { DEFAULT_VARIANT } from './playgroundLogic';

globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;

const props = { onChange: vi.fn(), idPrefix: 'a', supported: null, scoreMax: 1 };

describe('VariantFields mode control', () => {
  it('marks the backend-applied mode as pressed when no mode was picked', () => {
    render(<VariantFields {...props} v={DEFAULT_VARIANT} appliedMode="keyword" />);
    expect(screen.getByTestId('a-mode-keyword')).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByTestId('a-mode-vector')).toHaveAttribute('aria-checked', 'false');
  });
  it('marks the explicit pick', () => {
    render(<VariantFields {...props} v={{ ...DEFAULT_VARIANT, mode: 'hybrid' }} appliedMode="keyword" />);
    expect(screen.getByTestId('a-mode-hybrid')).toHaveAttribute('aria-checked', 'true');
  });
  it('clicking the selected explicit mode keeps it rather than silently reverting to default', () => {
    const onChange = vi.fn();
    render(<VariantFields {...props} onChange={onChange} v={{ ...DEFAULT_VARIANT, mode: 'vector' }} appliedMode="vector" />);
    fireEvent.click(screen.getByTestId('a-mode-vector'));
    expect(onChange).not.toHaveBeenCalled();
  });
  it('clicking the displayed applied mode makes it the explicit pick', () => {
    const onChange = vi.fn();
    render(<VariantFields {...props} onChange={onChange} v={DEFAULT_VARIANT} appliedMode="keyword" />);
    fireEvent.click(screen.getByTestId('a-mode-keyword'));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ mode: 'keyword' }));
  });
  it('an explicit pick overrides the applied mode', () => {
    const onChange = vi.fn();
    render(<VariantFields {...props} onChange={onChange} v={DEFAULT_VARIANT} appliedMode="keyword" />);
    fireEvent.click(screen.getByTestId('a-mode-hybrid'));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ mode: 'hybrid' }));
  });

  it('disables modes the source does not run, with a tooltip, from supported_modes', () => {
    const meta = { kind: null, suggestedMin: null, supportedModes: ['keyword' as const] };
    render(<VariantFields {...props} v={DEFAULT_VARIANT} meta={meta} />);
    expect(screen.getByTestId('a-mode-vector')).toBeDisabled();
    expect(screen.getByTestId('a-mode-keyword')).not.toBeDisabled();
    expect(screen.getByTestId('a-mode-vector').parentElement).toHaveAttribute('title', 'This source only supports Keyword');
  });
  it('keeps every mode enabled for several sources', () => {
    const meta = { kind: null, suggestedMin: null, supportedModes: ['keyword' as const] };
    render(<VariantFields {...props} v={DEFAULT_VARIANT} meta={meta} multiSource />);
    expect(screen.getByTestId('a-mode-vector')).not.toBeDisabled();
  });
  it('uses fine slider steps for rank_fusion', () => {
    const meta = { kind: 'rank_fusion' as const, suggestedMin: null, supportedModes: null };
    render(<VariantFields {...props} v={{ ...DEFAULT_VARIANT, minScore: 0.02 }} meta={meta} />);
    const thumb = screen.getAllByRole('slider')[1];
    expect(thumb).toHaveAttribute('aria-valuemax', '0.05');
    expect(screen.getByText('0.020')).toBeInTheDocument();
  });
  it('offers the suggested minimum as a hint and applies it only on click', () => {
    const onChange = vi.fn();
    const meta = { kind: 'cosine' as const, suggestedMin: 0.45, supportedModes: null };
    render(<VariantFields {...props} onChange={onChange} v={DEFAULT_VARIANT} meta={meta} />);
    expect(screen.getByTestId('a-suggested-min')).toHaveTextContent('Suggested minimum: 0.45');
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Apply' }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ minScore: 0.45 }));
  });
  it('works without any backend score meta (older server): all modes enabled, no hint', () => {
    render(<VariantFields {...props} v={DEFAULT_VARIANT} />);
    expect(screen.getByTestId('a-mode-vector')).not.toBeDisabled();
    expect(screen.getByTestId('a-mode-keyword')).not.toBeDisabled();
    expect(screen.queryByTestId('a-suggested-min')).toBeNull();
  });
  it('never leaves no mode selected: a single-mode source selects it even with no pick or a stale pick', () => {
    const { rerender } = render(<VariantFields {...props} supported={['vector']} v={DEFAULT_VARIANT} />);
    expect(screen.getByTestId('a-mode-vector')).toHaveAttribute('aria-checked', 'true');
    rerender(<VariantFields {...props} supported={['vector']} v={{ ...DEFAULT_VARIANT, mode: 'hybrid' }} />);
    expect(screen.getByTestId('a-mode-vector')).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByTestId('a-mode-hybrid')).toHaveAttribute('aria-checked', 'false');
  });
});
