// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { Tabs } from '@/components/ui/tabs';
import { SkillImportMcpTab } from './SkillImportMcpTab';
import type { McpSkillImportState } from './useMcpSkillImport';

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= ResizeObserverStub as unknown as typeof ResizeObserver;

const URI = 'skill://a/SKILL.md';

function stateWithWarnings(warnings: string[]): McpSkillImportState {
  return {
    loading: false,
    mcpServers: [],
    mcpServer: '',
    discovery: {
      server: 'figma',
      already_imported: {},
      skills: [{ uri: URI, name: 'a', discovery_mode: 'sep2640', file_count: 1, supported: true }],
    },
    discovering: false,
    discoverError: null,
    selectedUris: [] as string[],
    linkServer: false,
    setLinkServer: vi.fn(),
    mcpOutcomes: {
      [URI]: {
        state: 'done',
        result: { skill: 'a', status: 'Draft', files_stored: [], files_skipped: [], warnings },
      },
    },
    handleServerChange: vi.fn(),
    handleDiscover: vi.fn(),
    isSelectable: () => true,
    toggleUri: vi.fn(),
  } as unknown as McpSkillImportState;
}

describe('SkillImportMcpTab warnings', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders duplicate warning lines without React duplicate-key errors', () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    render(
      <Tabs value="mcp">
        <SkillImportMcpTab mcp={stateWithWarnings(['Unsupported field', 'Unsupported field'])} />
      </Tabs>
    );
    expect(screen.getAllByText('Unsupported field')).toHaveLength(2);
    const keyErrors = consoleError.mock.calls.filter((args) => String(args[0]).includes('same key'));
    expect(keyErrors).toHaveLength(0);
  });
});
