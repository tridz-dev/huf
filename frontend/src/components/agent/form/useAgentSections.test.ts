// @vitest-environment jsdom
import { useState } from 'react';
import { act, renderHook, waitFor } from '@testing-library/react';
import { useForm } from 'react-hook-form';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  getAgentSection: vi.fn(),
  updateAgentSection: vi.fn(),
}));
vi.mock('@/services/agentApi', async (orig) => ({
  ...(await orig<typeof import('@/services/agentApi')>()),
  getAgentSection: api.getAgentSection,
  updateAgentSection: api.updateAgentSection,
  getAgentDesktopAccess: vi.fn().mockResolvedValue({}),
  updateAgentDesktopAccess: vi.fn().mockResolvedValue(undefined),
}));
vi.mock('@/services/toolApi', () => ({ getToolFunctionsByName: vi.fn().mockResolvedValue([]) }));
vi.mock('@/services/mcpApi', () => ({ getReadableMCPServer: vi.fn() }));
vi.mock('@/components/chat/useChatAgentIdentity', () => ({ writeToolDetailsSetting: vi.fn() }));
vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

import { useAgentSections } from './useAgentSections';
import { mapAgentDocToFormValues } from './agentFormModel';
import type { AgentFormValues } from '../types';

const abilities = {
  tools: [], mcp: [], knowledge: [], skills: [], decisionBindings: [],
  dirty: { tools: false, knowledge: false, skills: false, decisions: false },
  hydrate: vi.fn(), markSaved: vi.fn(),
} as never;

let server: Record<string, unknown>;
let rev: string;

const onRenamed = vi.fn();

function useHarness() {
  const form = useForm<AgentFormValues>({ defaultValues: mapAgentDocToFormValues({}) });
  const sections = useAgentSections({ id: 'AG-1', isNew: false, form, abilities, canSave: true, onRenamed, onTabWithError: vi.fn() });
  return { form, sections };
}

// Like AgentFormPage: onRenamed moves the route, so the hook receives the new id.
function useRoutedHarness() {
  const form = useForm<AgentFormValues>({ defaultValues: mapAgentDocToFormValues({}) });
  const [id, setId] = useState('AG-1');
  const sections = useAgentSections({ id, isNew: false, form, abilities, canSave: true, onRenamed: (n) => { window.setTimeout(() => setId(n), 60); }, onTabWithError: vi.fn() });
  return { form, sections, id };
}

async function mount() {
  const hook = renderHook(useHarness);
  await waitFor(() => expect(hook.result.current.sections.loading).toBe(false));
  return hook;
}

beforeEach(() => {
  vi.clearAllMocks();
  server = { name: 'AG-1', agent_name: 'Bot', prompt_mode: 'Local', template_version_at_attach: 0, summary_prompt_mode: 'Local', summary_template_version_at_attach: 0, description: 'd', instructions: 'i' };
  rev = 'r1';
  api.getAgentSection.mockImplementation(async () => ({ name: 'AG-1', modified: rev, values: { ...server } }));
  api.updateAgentSection.mockImplementation(async () => ({ name: 'AG-1', modified: 'r-new' }));
});

describe('useAgentSections', () => {
  it('rename then a later section failing navigates only after all sections were attempted', async () => {
    const { result } = await mount();
    const order: string[] = [];
    api.updateAgentSection.mockImplementation(async (_t: string, section: string) => {
      order.push(section);
      if (order.length === 1) return { name: 'AG-2', modified: 'r2' };
      throw new Error('boom');
    });
    onRenamed.mockImplementation(() => order.push('navigate'));
    act(() => { result.current.form.setValue('agent_name', 'Renamed'); result.current.form.setValue('instructions', 'new'); result.current.form.setValue('max_turns', 7 as never); });
    await act(async () => { await result.current.sections.saveNow(); });
    expect(onRenamed).toHaveBeenCalledTimes(1);
    expect(order[order.length - 1]).toBe('navigate');
    expect(order.filter((x) => x !== 'navigate').length).toBeGreaterThanOrEqual(1);
  });

  it('rename then a conflict on a later section does not reload the old, now-missing name', async () => {
    const { result } = await mount();
    api.updateAgentSection.mockImplementation(async (_t: string, section: string, ...rest: unknown[]) => {
      void rest;
      if (section === 'general') return { name: 'AG-2', modified: 'r2' };
      throw new Error('TimestampMismatchError: Document has been modified after you have opened it');
    });
    act(() => { result.current.form.setValue('agent_name', 'Renamed'); result.current.form.setValue('instructions', 'new'); result.current.form.setValue('max_turns', 7 as never); });
    const loadsBefore = api.getAgentSection.mock.calls.length;
    await act(async () => { await result.current.sections.saveNow(); });
    await act(async () => { await new Promise((r) => setTimeout(r, 100)); });
    expect(onRenamed).toHaveBeenCalledWith('AG-2');
    expect(api.getAgentSection.mock.calls.length).toBe(loadsBefore);
  });

  it('after rename then a later section failure, no save is sent to the old name', async () => {
    const hook = renderHook(useRoutedHarness);
    await waitFor(() => expect(hook.result.current.sections.loading).toBe(false));
    const { result } = hook;
    const renamedServer = new Set<string>();
    const targets: string[] = [];
    api.getAgentSection.mockImplementation(async (name: string) => {
      if (renamedServer.has('AG-1') && name === 'AG-1') throw new Error('Agent AG-1 not found (404)');
      return { name, modified: rev, values: { ...server, agent_name: name === 'AG-2' ? 'Renamed' : server.agent_name } };
    });
    api.updateAgentSection.mockImplementation(async (target: string, section: string) => {
      targets.push(target);
      if (target === 'AG-1' && renamedServer.has('AG-1')) throw new Error('Agent AG-1 not found (404)');
      if (section === 'general') { renamedServer.add('AG-1'); return { name: 'AG-2', modified: 'r2' }; }
      throw new Error('boom');
    });
    act(() => { result.current.form.setValue('agent_name', 'Renamed'); result.current.form.setValue('max_turns', 7 as never); });
    await act(async () => { await result.current.sections.saveNow(); });
    await act(async () => { await new Promise((r) => setTimeout(r, 2200)); }); // past the autosave debounce
    expect(result.current.id).toBe('AG-2');
    expect(targets.filter((t) => t === 'AG-1').length).toBe(1); // only the rename itself
    expect(targets.slice(1).every((t) => t === 'AG-2')).toBe(true);
  });

  it('a save queued during the rename save goes to the new name, not the old one', async () => {
    const hook = renderHook(useRoutedHarness);
    await waitFor(() => expect(hook.result.current.sections.loading).toBe(false));
    const { result } = hook;
    const gone = new Set<string>();
    const targets: string[] = [];
    api.getAgentSection.mockImplementation(async (name: string) => {
      if (gone.has(name)) throw new Error(`Agent ${name} not found`);
      return { name, modified: rev, values: { ...server, agent_name: name === 'AG-2' ? 'Renamed' : server.agent_name } };
    });
    let release!: () => void;
    api.updateAgentSection.mockImplementation(async (target: string, section: string) => {
      targets.push(`${section}@${target}`);
      if (gone.has(target)) throw new Error(`Agent ${target} not found`);
      if (section === 'general') { await new Promise<void>((r) => { release = r; }); gone.add('AG-1'); return { name: 'AG-2', modified: 'r2' }; }
      throw new Error('boom');
    });
    act(() => { result.current.form.setValue('agent_name', 'Renamed'); result.current.form.setValue('max_turns', 7 as never); });
    let first!: Promise<void>;
    act(() => { first = result.current.sections.saveNow(); });
    await waitFor(() => expect(targets).toEqual(['general@AG-1']));
    await act(async () => { await result.current.sections.saveNow(); }); // queued while the rename is in flight
    await act(async () => { release(); await first; await new Promise((r) => setTimeout(r, 400)); });
    expect(result.current.id).toBe('AG-2');
    expect(targets.some((t) => t.endsWith('@AG-1') && t !== 'general@AG-1')).toBe(false);
  });

  it('FEF-A: loading an agent with 0 template versions triggers no save', async () => {
    const { result } = await mount();
    await act(async () => { await new Promise((r) => setTimeout(r, 1900)); }); // past the 1500ms autosave debounce
    expect(api.updateAgentSection).not.toHaveBeenCalled();
    expect(result.current.sections.hasUnsaved).toBe(false);
  });

  it('FEF-B: an explicit save made during an in-flight autosave is rerun as explicit', async () => {
    const { result } = await mount();
    let release!: () => void;
    api.updateAgentSection.mockImplementationOnce(() => new Promise((res) => { release = () => res({ name: 'AG-1', modified: 'r2' }); }));
    act(() => { result.current.form.setValue('description', 'one'); });
    let first!: Promise<void>;
    act(() => { first = result.current.sections.saveNow(); });
    await waitFor(() => expect(api.updateAgentSection).toHaveBeenCalledTimes(1));
    // An autosave-style pending first, then an explicit one: explicit must win.
    act(() => { result.current.form.setValue('agent_name', 'Renamed'); });
    await act(async () => { await result.current.sections.saveNow(); });
    await act(async () => { release(); await first; });
    await waitFor(() => expect(api.updateAgentSection).toHaveBeenCalledTimes(2));
    const payload = api.updateAgentSection.mock.calls[1][2] as Record<string, unknown>;
    expect(payload.agent_name).toBe('Renamed');
  });

  it('FEF-C: after a conflict, retry refreshes revisions and reports conflicting fields', async () => {
    const { result } = await mount();
    act(() => { result.current.form.setValue('description', 'mine'); result.current.form.setValue('instructions', 'mine-i'); });
    server = { ...server, description: 'theirs', agent_name: 'Server Name' }; // description conflicts, agent_name does not
    rev = 'r9';
    api.updateAgentSection.mockRejectedValueOnce(new Error('Document has been modified after you have opened it'));
    await act(async () => { await result.current.sections.saveNow(); });
    await waitFor(() => expect(result.current.sections.conflictFields).toEqual(['description'])); // reloaded automatically, no Retry click
    expect(result.current.sections.conflictFields).toEqual(['description']);
    expect(result.current.form.getValues('agent_name')).toBe('Server Name');
    expect(api.updateAgentSection).toHaveBeenCalledTimes(1); // only the original failed save; no auto-save after reload
  });

  it('a TimestampMismatchError reloads the latest automatically, so Keep mine / Use theirs show without Retry', async () => {
    const { result } = await mount();
    act(() => { result.current.form.setValue('description', 'mine'); });
    server = { ...server, description: 'theirs' };
    rev = 'r9';
    api.updateAgentSection.mockRejectedValueOnce(new Error('TimestampMismatchError: Document has been modified after you have opened it'));
    await act(async () => { await result.current.sections.saveNow(); });
    await waitFor(() => expect(result.current.sections.conflictFields).toEqual(['description']));
  });

  async function conflicted() {
    const hook = await mount();
    act(() => { hook.result.current.form.setValue('description', 'mine'); hook.result.current.form.setValue('instructions', 'mine-i'); });
    server = { ...server, description: 'theirs' };
    rev = 'r9';
    api.updateAgentSection.mockRejectedValueOnce(new Error('Document has been modified after you have opened it'));
    await act(async () => { await hook.result.current.sections.saveNow(); });
    await waitFor(() => expect(hook.result.current.sections.conflictFields).toEqual(['description']));
    api.updateAgentSection.mockClear();
    return hook;
  }

  it('conflict: no save call until resolved', async () => {
    const { result } = await conflicted();
    expect(result.current.sections.conflictFields).toEqual(['description']);
    expect(api.updateAgentSection).not.toHaveBeenCalled();
    await act(async () => { await result.current.sections.saveNow(); });
    expect(api.updateAgentSection).not.toHaveBeenCalled();
  });

  it('Use theirs takes the server value', async () => {
    const { result } = await conflicted();
    act(() => { result.current.sections.resolveConflict('description', 'theirs'); });
    expect(result.current.form.getValues('description')).toBe('theirs');
    expect(result.current.sections.conflictFields).toEqual([]);
  });

  it('Keep mine saves the local value with the fresh revision', async () => {
    const { result } = await conflicted();
    act(() => { result.current.sections.resolveConflict('description', 'mine'); });
    await act(async () => { await result.current.sections.saveNow(); });
    const last = api.updateAgentSection.mock.calls.at(-1)!;
    expect((last[2] as Record<string, unknown>).description).toBe('mine');
    expect(last[3]).toBe('r9');
  });

  it('Keep mine force-saves immediately without another click', async () => {
    const { result } = await conflicted();
    api.updateAgentSection.mockClear();
    await act(async () => { result.current.sections.resolveConflict('description', 'mine'); await new Promise((r) => setTimeout(r, 20)); });
    const last = api.updateAgentSection.mock.calls.at(-1)!;
    expect((last[2] as Record<string, unknown>).description).toBe('mine');
    expect(last[3]).toBe('r9');
    expect(result.current.sections.status).toBe('saved');
  });

  it('partial reload keeps the error and does not save', async () => {
    const { result } = await mount();
    act(() => { result.current.form.setValue('description', 'mine'); });
    api.updateAgentSection.mockRejectedValueOnce(new Error('Document has been modified after you have opened it'));
    api.getAgentSection.mockImplementation(async (_id: string, sec: string) => {
      if (sec === 'tools') throw new Error('down');
      return { name: 'AG-1', modified: rev, values: { ...server } };
    });
    await act(async () => { await result.current.sections.saveNow(); });
    api.updateAgentSection.mockClear();
    await act(async () => { await result.current.sections.retry(); });
    expect(api.updateAgentSection).not.toHaveBeenCalled();
    expect(result.current.sections.status).toBe('error');
  });
});
