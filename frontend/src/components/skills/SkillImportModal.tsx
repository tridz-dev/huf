import { useEffect, useState } from 'react';
import { GitBranch, Loader2, Upload, Globe, Server } from 'lucide-react';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Checkbox } from '@/components/ui/checkbox';
import { Badge } from '@/components/ui/badge';
import { Alert, AlertDescription } from '@/components/ui/alert';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import {
  discoverMcpSkills,
  getEnabledMcpServers,
  importMcpSkill,
  importSkillFromGit,
  importSkillFromCommonDestination,
  importSkillFromHuf,
  getSkillDestinations,
  type SkillDestination,
} from '@/services/skillApi';
import type {
  McpServerOption,
  McpSkillDiscovery,
  McpSkillEntry,
  McpSkillImportResult,
  SkillDiscoveryMode,
} from '@/types/skill.types';
import { formatSize } from '@/components/knowledge/import/importHelpers';
import { cn } from '@/lib/utils';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { toast } from 'sonner';

interface SkillImportModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSuccess?: () => void;
}

const DISCOVERY_MODE_LABEL: Record<SkillDiscoveryMode, string> = {
  sep2640: 'Skills list',
  index: 'Index file',
  resources: 'Resource scan',
};

type McpImportOutcome =
  | { state: 'done'; result: McpSkillImportResult }
  | { state: 'failed'; message: string };

export function SkillImportModal({ open, onOpenChange, onSuccess }: SkillImportModalProps) {
  const [activeTab, setActiveTab] = useState('git');
  const [repoUrl, setRepoUrl] = useState('');
  const [path, setPath] = useState('skills');
  const [ref, setRef] = useState('main');
  const [destinationName, setDestinationName] = useState('');
  const [destinations, setDestinations] = useState<SkillDestination[]>([]);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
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
      getSkillDestinations()
        .then((data) => setDestinations(data || []))
        .catch(() => setDestinations([]));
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

  const resetForm = () => {
    setRepoUrl('');
    setPath('skills');
    setRef('main');
    setDestinationName('');
    setSelectedFile(null);
    setMcpServer('');
    setLinkServer(true);
    clearDiscovery();
    setActiveTab('git');
  };

  const handleClose = () => {
    if (!loading) {
      onOpenChange(false);
      resetForm();
    }
  };

  const handleGitImport = async () => {
    if (!repoUrl.trim()) {
      toast.error('Repository URL is required');
      return;
    }
    setLoading(true);
    try {
      const result = await importSkillFromGit(repoUrl.trim(), path.trim() || 'skills', ref.trim() || 'main');
      if (result.success) {
        toast.success(result.message || 'Skills imported successfully');
        onSuccess?.();
        handleClose();
      } else {
        toast.error(result.message || 'Import failed');
      }
    } catch (error) {
      toast.error(getFrappeErrorMessage(error) || 'Failed to import skills from Git');
    } finally {
      setLoading(false);
    }
  };

  const handleCommonImport = async () => {
    if (!destinationName.trim()) {
      toast.error('Destination name is required');
      return;
    }
    setLoading(true);
    try {
      const result = await importSkillFromCommonDestination(destinationName.trim());
      if (result.success) {
        toast.success(result.message || 'Skills imported successfully');
        onSuccess?.();
        handleClose();
      } else {
        toast.error(result.message || 'Import failed');
      }
    } catch (error) {
      toast.error(getFrappeErrorMessage(error) || 'Failed to import skills from common destination');
    } finally {
      setLoading(false);
    }
  };

  const handleHufImport = async () => {
    if (!selectedFile) {
      toast.error('Please select a .huf file');
      return;
    }
    setLoading(true);
    try {
      const result = await importSkillFromHuf(selectedFile);
      if (result.skill) {
        toast.success(`Skill '${result.skill}' imported successfully`);
        onSuccess?.();
        handleClose();
      } else {
        toast.error(result.message || 'Import failed');
      }
    } catch (error) {
      toast.error(getFrappeErrorMessage(error) || 'Failed to import skill from .huf');
    } finally {
      setLoading(false);
    }
  };

  const handleMcpServerChange = (value: string) => {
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

  const handleMcpImport = async () => {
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

  const handleImport = () => {
    if (activeTab === 'mcp') return handleMcpImport();
    if (activeTab === 'git') return handleGitImport();
    if (activeTab === 'huf') return handleHufImport();
    return handleCommonImport();
  };

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent className={activeTab === 'mcp' ? 'sm:max-w-3xl' : 'sm:max-w-lg'}>
        <DialogHeader>
          <DialogTitle>Import skills</DialogTitle>
          <DialogDescription>
            Import skills from a Git repository, a common destination, a .huf file or an MCP server.
          </DialogDescription>
        </DialogHeader>

        <Tabs value={activeTab} onValueChange={setActiveTab} className="w-full">
          <TabsList className="grid w-full grid-cols-4">
            <TabsTrigger value="git">
              <GitBranch className="w-4 h-4 mr-2" />
              Git
            </TabsTrigger>
            <TabsTrigger value="common">
              <Globe className="w-4 h-4 mr-2" />
              Common
            </TabsTrigger>
            <TabsTrigger value="huf">
              <Upload className="w-4 h-4 mr-2" />
              Upload .huf
            </TabsTrigger>
            <TabsTrigger value="mcp">
              <Server className="w-4 h-4 mr-2" />
              MCP server
            </TabsTrigger>
          </TabsList>

          <TabsContent value="git" className="space-y-4 mt-4">
            <div className="space-y-2">
              <Label htmlFor="repo_url">Repository URL</Label>
              <Input
                id="repo_url"
                placeholder="https://github.com/org/repo"
                value={repoUrl}
                onChange={(e) => setRepoUrl(e.target.value)}
                disabled={loading}
              />
            </div>
            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-2">
                <Label htmlFor="path">Path</Label>
                <Input
                  id="path"
                  placeholder="skills"
                  value={path}
                  onChange={(e) => setPath(e.target.value)}
                  disabled={loading}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="ref">Ref</Label>
                <Input
                  id="ref"
                  placeholder="main"
                  value={ref}
                  onChange={(e) => setRef(e.target.value)}
                  disabled={loading}
                />
              </div>
            </div>
          </TabsContent>

          <TabsContent value="common" className="space-y-4 mt-4">
            <div className="space-y-2">
              <Label htmlFor="destination_name">Destination</Label>
              <Select
                value={destinationName || '__none'}
                onValueChange={(value) => setDestinationName(value === '__none' ? '' : value)}
                disabled={loading}
              >
                <SelectTrigger id="destination_name">
                  <SelectValue placeholder="Select a destination..." />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="__none" disabled>
                    Select a destination...
                  </SelectItem>
                  {destinations.map((dest) => (
                    <SelectItem key={dest.name} value={dest.name}>
                      {dest.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {destinations.length === 0 && (
                <p className="text-xs text-muted-foreground">
                  No destinations configured. Add one in Agent Settings.
                </p>
              )}
            </div>
          </TabsContent>

          <TabsContent value="huf" className="space-y-4 mt-4">
            <div className="space-y-2">
              <Label htmlFor="huf_file">Skill package (.huf)</Label>
              <Input
                id="huf_file"
                type="file"
                accept=".huf"
                onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
                disabled={loading}
              />
              <p className="text-xs text-muted-foreground">
                Select a .huf file exported from Huf.
              </p>
            </div>
          </TabsContent>
          <TabsContent value="mcp" className="space-y-4 mt-4">
            <div className="space-y-2">
              <Label htmlFor="mcp_server">MCP server</Label>
              <div className="flex gap-2">
                <Select
                  value={mcpServer || '__none'}
                  onValueChange={handleMcpServerChange}
                  disabled={loading || discovering}
                >
                  <SelectTrigger id="mcp_server">
                    <SelectValue placeholder="Select a server..." />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="__none" disabled>
                      Select a server...
                    </SelectItem>
                    {mcpServers.map((server) => (
                      <SelectItem key={server.name} value={server.name}>
                        {server.server_name || server.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Button
                  type="button"
                  variant="outline"
                  onClick={handleDiscover}
                  disabled={!mcpServer || discovering || loading}
                >
                  {discovering && <Loader2 className="w-4 h-4 mr-2 animate-spin" />}
                  Discover
                </Button>
              </div>
              {mcpServers.length === 0 && (
                <p className="text-xs text-muted-foreground">
                  No enabled MCP servers. Add and enable one under MCP servers first.
                </p>
              )}
            </div>

            {discoverError && (
              <Alert variant="destructive">
                <AlertDescription>{discoverError}</AlertDescription>
              </Alert>
            )}

            {discovery && discovery.skills.length === 0 && (
              <p className="text-sm text-muted-foreground">This server does not publish any skills.</p>
            )}

            {discovery && discovery.skills.length > 0 && (
              <div className="space-y-3">
                <div className="max-h-72 overflow-auto rounded-md border border-border">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead />
                        <TableHead>Skill</TableHead>
                        <TableHead>Files</TableHead>
                        <TableHead>Size</TableHead>
                        <TableHead>Found by</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {discovery.skills.map((entry) => {
                        const existing = discovery.already_imported?.[entry.uri];
                        const outcome = mcpOutcomes[entry.uri];
                        const selectable = isSelectable(entry);
                        return (
                          <TableRow key={entry.uri} className={cn(!entry.supported && 'text-muted-foreground')}>
                            <TableCell className="align-top">
                              <Checkbox
                                aria-label={`Select ${entry.name}`}
                                checked={selectedUris.includes(entry.uri)}
                                disabled={!selectable || loading}
                                onCheckedChange={(checked) => toggleUri(entry.uri, checked === true)}
                              />
                            </TableCell>
                            <TableCell className="align-top">
                              <div className="font-medium text-ink">{entry.name}</div>
                              {entry.description && (
                                <div className="text-xs text-muted-foreground line-clamp-2">{entry.description}</div>
                              )}
                              {!entry.supported && (
                                <div className="mt-1 text-xs text-warning">
                                  Not supported: {entry.unsupported_reason || 'this skill cannot be imported'}
                                </div>
                              )}
                              {existing && (
                                <div className="mt-1 text-xs text-muted-foreground">Already imported as {existing}</div>
                              )}
                              {outcome?.state === 'done' && (
                                <div className="mt-1 space-y-1 text-xs">
                                  <div className="text-good">
                                    Draft: review then activate ({outcome.result.skill})
                                  </div>
                                  {outcome.result.files_skipped.length > 0 && (
                                    <div className="text-muted-foreground">
                                      Not stored: {outcome.result.files_skipped.map((f) => f.file_path).join(', ')}
                                    </div>
                                  )}
                                  {outcome.result.warnings.map((w) => (
                                    <div key={w} className="text-warning">
                                      {w}
                                    </div>
                                  ))}
                                </div>
                              )}
                              {outcome?.state === 'failed' && (
                                <div className="mt-1 text-xs text-destructive">{outcome.message}</div>
                              )}
                            </TableCell>
                            <TableCell className="align-top whitespace-nowrap">{entry.file_count}</TableCell>
                            <TableCell className="align-top whitespace-nowrap">
                              {entry.declared_bytes == null ? 'Unknown' : formatSize(entry.declared_bytes)}
                            </TableCell>
                            <TableCell className="align-top">
                              <Badge variant="pill-neutral">{DISCOVERY_MODE_LABEL[entry.discovery_mode]}</Badge>
                            </TableCell>
                          </TableRow>
                        );
                      })}
                    </TableBody>
                  </Table>
                </div>
                <div className="flex items-center gap-2">
                  <Checkbox
                    id="link_server"
                    checked={linkServer}
                    onCheckedChange={(checked) => setLinkServer(checked === true)}
                    disabled={loading}
                  />
                  <Label htmlFor="link_server">
                    Attach this server to imported skills so agents can use its tools
                  </Label>
                </div>
                <p className="text-xs text-muted-foreground">
                  Skills are imported as drafts. Review each one, then activate it.
                </p>
              </div>
            )}
          </TabsContent>
        </Tabs>

        <DialogFooter>
          <Button variant="outline" onClick={handleClose} disabled={loading}>
            {activeTab === 'mcp' && Object.values(mcpOutcomes).some((o) => o.state === 'done')
              ? 'Close'
              : 'Cancel'}
          </Button>
          <Button
            onClick={handleImport}
            disabled={loading || (activeTab === 'mcp' && selectedUris.length === 0)}
          >
            {loading && <Loader2 className="w-4 h-4 mr-2 animate-spin" />}
            {activeTab === 'mcp'
              ? selectedUris.length > 0
                ? `Import selected (${selectedUris.length})`
                : 'Import selected'
              : 'Import'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default SkillImportModal;
