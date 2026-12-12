// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { McpSkillDiscovery } from '@/types/skill.types';

const api = vi.hoisted(() => ({
  getEnabledMcpServers: vi.fn(),
  discoverMcpSkills: vi.fn(),
  importMcpSkill: vi.fn(),
}));
vi.mock('@/services/skillApi', () => api);
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { useMcpSkillImport } from './useMcpSkillImport';

const DISCOVERY: McpSkillDiscovery = {
  server: 'figma',
  already_imported: { 'skill://old/SKILL.md': 'old-skill' },
  skills: [
    { uri: 'skill://a/SKILL.md', name: 'a', discovery_mode: 'sep2640', file_count: 1, supported: true },
    { uri: 'skill://old/SKILL.md', name: 'old-skill', discovery_mode: 'index', file_count: 1, supported: true },
    { uri: 'skill://bad/SKILL.md', name: 'bad', discovery_mode: 'resources', file_count: 1, supported: false },
  ],
};

const IMPORTED = { skill: 'a', status: 'Draft', files_stored: [], files_skipped: [], warnings: [] };

describe('useMcpSkillImport', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getEnabledMcpServers.mockResolvedValue([{ name: 'figma', server_name: 'Figma' }]);
    api.discoverMcpSkills.mockResolvedValue(DISCOVERY);
  });

  const setup = () => {
    const setLoading = vi.fn();
    const onSuccess = vi.fn();
    const hook = renderHook(() => useMcpSkillImport({ open: true, loading: false, setLoading, onSuccess }));
    return { ...hook, setLoading, onSuccess };
  };

  it('only makes supported, not-yet-imported skills selectable', async () => {
    const { result } = setup();
    await waitFor(() => expect(result.current.mcpServers).toHaveLength(1));
    act(() => result.current.handleServerChange('figma'));
    await act(() => result.current.handleDiscover());
    const [fresh, imported, unsupported] = DISCOVERY.skills;
    expect(result.current.isSelectable(fresh)).toBe(true);
    expect(result.current.isSelectable(imported)).toBe(false);
    expect(result.current.isSelectable(unsupported)).toBe(false);
  });

  it('records the outcome of an import and clears the selection', async () => {
    api.importMcpSkill.mockResolvedValue(IMPORTED);
    const { result, onSuccess, setLoading } = setup();
    act(() => result.current.handleServerChange('figma'));
    await act(() => result.current.handleDiscover());
    act(() => result.current.toggleUri('skill://a/SKILL.md', true));
    await act(() => result.current.handleImport());
    expect(api.importMcpSkill).toHaveBeenCalledWith('figma', 'skill://a/SKILL.md', 1);
    expect(result.current.mcpOutcomes['skill://a/SKILL.md']).toEqual({ state: 'done', result: IMPORTED });
    expect(result.current.selectedUris).toEqual([]);
    expect(result.current.hasImported).toBe(true);
    expect(onSuccess).toHaveBeenCalledTimes(1);
    expect(setLoading).toHaveBeenLastCalledWith(false);
  });

  it('keeps failed skills selected and reset() clears the state', async () => {
    api.importMcpSkill.mockRejectedValue(new Error('boom'));
    const { result, onSuccess } = setup();
    act(() => result.current.handleServerChange('figma'));
    await act(() => result.current.handleDiscover());
    act(() => result.current.toggleUri('skill://a/SKILL.md', true));
    await act(() => result.current.handleImport());
    expect(result.current.mcpOutcomes['skill://a/SKILL.md'].state).toBe('failed');
    expect(result.current.selectedUris).toEqual(['skill://a/SKILL.md']);
    expect(onSuccess).not.toHaveBeenCalled();
    act(() => result.current.reset());
    expect(result.current.mcpServer).toBe('');
    expect(result.current.discovery).toBeNull();
    expect(result.current.selectedUris).toEqual([]);
    expect(result.current.mcpOutcomes).toEqual({});
  });
});
