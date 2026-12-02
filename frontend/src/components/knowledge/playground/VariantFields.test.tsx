// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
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
});
