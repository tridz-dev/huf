// @vitest-environment jsdom
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';

const getEnabled = vi.fn();
const setEnabledApi = vi.fn();
vi.mock('@/services/chatApi', () => ({
  getConversationToolsEnabled: (...a: unknown[]) => getEnabled(...a),
  setConversationToolsEnabled: (...a: unknown[]) => setEnabledApi(...a),
}));
vi.mock('sonner', () => ({ toast: { error: vi.fn() } }));

import { useConversationTools } from './useConversationTools';
import { render, screen, fireEvent } from '@testing-library/react';
import { ToolsToggle } from './ToolsToggle';

beforeEach(() => {
  vi.clearAllMocks();
  getEnabled.mockResolvedValue(true);
  setEnabledApi.mockResolvedValue({ success: true });
});

describe('useConversationTools', () => {
  it('defaults on and, in a new chat, toggles locally without calling the server', async () => {
    const created = { current: null as string | null };
    const { result } = renderHook(() => useConversationTools(null, created));
    expect(result.current.toolsEnabled).toBe(true);
    await act(async () => { await result.current.toggleTools(); });
    expect(result.current.toolsEnabled).toBe(false);
    expect(result.current.toolsEnabledRef.current).toBe(false);
    expect(setEnabledApi).not.toHaveBeenCalled();
  });

  it('keeps the local off value when the new chat gets its id (no reload from the server)', async () => {
    const created = { current: null as string | null };
    const { result, rerender } = renderHook(({ id }) => useConversationTools(id, created), { initialProps: { id: null as string | null } });
    await act(async () => { await result.current.toggleTools(); });
    created.current = 'CONV-1';
    rerender({ id: 'CONV-1' });
    expect(getEnabled).not.toHaveBeenCalled();
    expect(result.current.toolsEnabled).toBe(false);
  });

  it('loads the persisted value for an existing conversation and persists a toggle', async () => {
    getEnabled.mockResolvedValue(false);
    const created = { current: null as string | null };
    const { result } = renderHook(() => useConversationTools('CONV-2', created));
    await waitFor(() => expect(result.current.toolsEnabled).toBe(false));
    await act(async () => { await result.current.toggleTools(); });
    expect(setEnabledApi).toHaveBeenCalledWith('CONV-2', true);
    expect(result.current.toolsEnabled).toBe(true);
  });

  it('rolls back when the server refuses', async () => {
    setEnabledApi.mockResolvedValue({ success: false });
    const created = { current: null as string | null };
    const { result } = renderHook(() => useConversationTools('CONV-3', created));
    await waitFor(() => expect(getEnabled).toHaveBeenCalled());
    await act(async () => { await result.current.toggleTools(); });
    expect(result.current.toolsEnabled).toBe(true);
  });

  it('persistOffForCreated is a no-op while tools are on', async () => {
    const created = { current: null as string | null };
    const { result } = renderHook(() => useConversationTools(null, created));
    await act(async () => { await result.current.persistOffForCreated('X'); });
    expect(setEnabledApi).not.toHaveBeenCalled();
    await act(async () => { await result.current.toggleTools(); });
    await act(async () => { await result.current.persistOffForCreated('X'); });
    expect(setEnabledApi).toHaveBeenCalledWith('X', false);
  });
});

describe('ToolsToggle', () => {
  it('shows the Tools off chip only when off and fires onToggle', () => {
    const onToggle = vi.fn();
    const { rerender } = render(<ToolsToggle toolsEnabled onToggle={onToggle} />);
    expect(screen.queryByTestId('composer-tools-off-chip')).toBeNull();
    rerender(<ToolsToggle toolsEnabled={false} onToggle={onToggle} />);
    expect(screen.getByText('Tools off')).toBeTruthy();
    fireEvent.click(screen.getByTestId('composer-tools-toggle'));
    expect(onToggle).toHaveBeenCalled();
  });
});
