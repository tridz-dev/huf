import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { discoverMcpSkills, getEnabledMcpServers, importMcpSkill } from '@/services/skillApi';
import type {
  McpServerOption,
  McpSkillDiscovery,
  McpSkillEntry,
  McpSkillImportResult,
} from '@/types/skill.types';
import { getFrappeErrorMessage } from '@/lib/frappe-error';

export type McpImportOutcome =
  | { state: 'done'; result: McpSkillImportResult }
  | { state: 'failed'; message: string };

interface UseMcpSkillImportOptions {
  open: boolean;
  loading: boolean;
  setLoading: (loading: boolean) => void;
  onSuccess?: () => void;
}

export function useMcpSkillImport({ open, loading, setLoading, onSuccess }: UseMcpSkillImportOptions) {
  const [mcpServers, setMcpServers] = useState<McpServerOption[]>([]);
  const [mcpServer, setMcpServer] = useState('');
  const [discovery, setDiscovery] = useState<McpSkillDiscovery | null>(null);
  const [discovering, setDiscovering] = useState(false);
  const [discoverError, setDiscoverError] = useState('');
  const [selectedUris, setSelectedUris] = useState<string[]>([]);
  const [linkServer, setLinkServer] = useState(true);
  const [mcpOutcomes, setMcpOutcomes] = useState<Record<string, McpImportOutcome>>({});

  useEffect(() => {
    if (open) {
      getEnabledMcpServers()
        .then((data) => setMcpServers(data || []))
        .catch(() => setMcpServers([]));
    }
  }, [open]);

  const clearDiscovery = () => {
    setDiscovery(null);
    setDiscoverError('');
    setSelectedUris([]);
    setMcpOutcomes({});
  };

  const reset = () => {
    setMcpServer('');
    setLinkServer(true);
    clearDiscovery();
  };

  const handleServerChange = (value: string) => {
    setMcpServer(value === '__none' ? '' : value);
    clearDiscovery();
  };

  const handleDiscover = async () => {
    if (!mcpServer) {
      toast.error('Select an MCP server');
      return;
    }
    setDiscovering(true);
    clearDiscovery();
    try {
      const result = await discoverMcpSkills(mcpServer);
      setDiscovery(result);
    } catch (error) {
      setDiscoverError(getFrappeErrorMessage(error) || 'Could not list skills on this server');
    } finally {
      setDiscovering(false);
    }
  };

  const isSelectable = (entry: McpSkillEntry) =>
    entry.supported && !discovery?.already_imported?.[entry.uri] && mcpOutcomes[entry.uri]?.state !== 'done';

  const toggleUri = (uri: string, checked: boolean) => {
    setSelectedUris((prev) => (checked ? [...prev.filter((u) => u !== uri), uri] : prev.filter((u) => u !== uri)));
  };

  const handleImport = async () => {
    if (!discovery || selectedUris.length === 0) {
      toast.error('Select at least one skill to import');
      return;
    }
    setLoading(true);
    let imported = 0;
    const remaining: string[] = [];
    for (const uri of selectedUris) {
      try {
        const result = await importMcpSkill(discovery.server, uri, linkServer ? 1 : 0);
        imported += 1;
        setMcpOutcomes((prev) => ({ ...prev, [uri]: { state: 'done', result } }));
      } catch (error) {
        remaining.push(uri);
        setMcpOutcomes((prev) => ({
          ...prev,
          [uri]: { state: 'failed', message: getFrappeErrorMessage(error) || 'Import failed' },
        }));
      }
    }
    setSelectedUris(remaining);
    setLoading(false);
    if (imported > 0) {
      toast.success(
        imported === 1
          ? 'Imported 1 skill as a draft. Review it, then activate it.'
          : `Imported ${imported} skills as drafts. Review them, then activate them.`
      );
      onSuccess?.();
    }
    if (remaining.length > 0) {
      toast.error(`${remaining.length} skill${remaining.length === 1 ? '' : 's'} could not be imported`);
    }
  };

  return {
    loading,
    mcpServers,
    mcpServer,
    discovery,
    discovering,
    discoverError,
    selectedUris,
    linkServer,
    setLinkServer,
    mcpOutcomes,
    hasImported: Object.values(mcpOutcomes).some((o) => o.state === 'done'),
    reset,
    handleServerChange,
    handleDiscover,
    handleImport,
    isSelectable,
    toggleUri,
  };
}

export type McpSkillImportState = ReturnType<typeof useMcpSkillImport>;
