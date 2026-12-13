// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatRailFilter, SEARCH_DEBOUNCE_MS } from './ChatRailFilter';
import { ChatRailToolbar } from './ChatRailToolbar';

beforeEach(() => vi.useFakeTimers());
afterEach(() => { cleanup(); vi.useRealTimers(); });

function setup(agent = '') {
  const onSearchChange = vi.fn();
  const onAgentChange = vi.fn();
  render(<ChatRailFilter onSearchChange={onSearchChange} agent={agent} agents={['Alpha', 'Beta']} onAgentChange={onAgentChange} />);
  return { onSearchChange, onAgentChange, input: screen.getByRole('searchbox') as HTMLInputElement };
}

describe('ChatRailFilter', () => {
  it('debounces the title search', () => {
    const { onSearchChange, input } = setup();
    act(() => { vi.advanceTimersByTime(SEARCH_DEBOUNCE_MS); });
    onSearchChange.mockClear();
    fireEvent.change(input, { target: { value: 'plan' } });
    act(() => { vi.advanceTimersByTime(SEARCH_DEBOUNCE_MS - 50); });
    expect(onSearchChange).not.toHaveBeenCalled();
    act(() => { vi.advanceTimersByTime(60); });
    expect(onSearchChange).toHaveBeenCalledWith('plan');
  });

  it('Escape clears the search and the agent filter', () => {
    const { onSearchChange, onAgentChange, input } = setup('Alpha');
    fireEvent.change(input, { target: { value: 'plan' } });
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(input.value).toBe('');
    expect(onSearchChange).toHaveBeenCalledWith('');
    expect(onAgentChange).toHaveBeenCalledWith('');
  });

  it('agent filter is a labelled, keyboard-operable menu button', () => {
    setup('Alpha');
    const btn = screen.getByRole('button', { name: 'Agent filter: Alpha' });
    expect(btn.tagName).toBe('BUTTON');
    expect(screen.getByRole('button', { name: 'Clear search and filter' })).toBeTruthy();
  });
});

describe('ChatRailToolbar', () => {
  it('merges Hub and the collapse button in one row', () => {
    render(<MemoryRouter><ChatRailToolbar onToggleRail={vi.fn()} /></MemoryRouter>);
    expect(screen.getByText('Hub')).toBeTruthy();
    expect(screen.getByText('Collapse conversation rail')).toBeTruthy();
  });
});
