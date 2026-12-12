import { Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Checkbox } from '@/components/ui/checkbox';
import { Badge } from '@/components/ui/badge';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { TabsContent } from '@/components/ui/tabs';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import type { SkillDiscoveryMode } from '@/types/skill.types';
import { formatSize } from '@/components/knowledge/import/importHelpers';
import { cn } from '@/lib/utils';
import type { McpSkillImportState } from './useMcpSkillImport';

const DISCOVERY_MODE_LABEL: Record<SkillDiscoveryMode, string> = {
  sep2640: 'Skills list',
  index: 'Index file',
  resources: 'Resource scan',
};

interface SkillImportMcpTabProps {
  mcp: McpSkillImportState;
}

export function SkillImportMcpTab({ mcp }: SkillImportMcpTabProps) {
  const {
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
    handleServerChange,
    handleDiscover,
    isSelectable,
    toggleUri,
  } = mcp;

  return (
    <TabsContent value="mcp" className="space-y-4 mt-4">
    <div className="space-y-2">
      <Label htmlFor="mcp_server">MCP server</Label>
      <div className="flex gap-2">
        <Select
          value={mcpServer || '__none'}
          onValueChange={handleServerChange}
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
                          {outcome.result.warnings.map((w, i) => (
                            <div key={`${i}:${w}`} className="text-warning">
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
  );
}
