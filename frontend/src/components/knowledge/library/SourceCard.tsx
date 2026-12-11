import { MoreVertical, Pause, Pencil, Play, Plus, Search, Trash2 } from 'lucide-react';
import { documentCountLabel } from '@/lib/knowledge/documentCount';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu';
import { BaseCard } from '@/components/dashboard/cards/BaseCard';
import { HEALTH_BADGE, HEALTH_HINT, HEALTH_LABEL, type SourceHealth } from '@/components/agent/knowledge/sourceHealth';
import { formatTimeAgo } from '@/utils/time';
import type { LibraryRow } from '@/services/knowledge/libraryApi';
import { backendLabel } from './backendLabel';

interface SourceCardProps {
  source: LibraryRow;
  agentCount: number;
  onOpen: () => void;
  onTest: () => void;
  onAddFiles?: () => void;
  onRename: () => void;
  onToggleDisabled: () => void;
  /** Absent when the person may not delete sources. */
  onDelete?: () => void;
}

/** The one primary action that fits the source's state. */
function primaryAction(health: SourceHealth, p: SourceCardProps): { label: string; onClick: () => void; primary?: boolean } | null {
  switch (health) {
    case 'empty':
      return p.onAddFiles ? { label: 'Add content', onClick: p.onAddFiles } : null;
    case 'broken':
    case 'attention':
      return { label: 'Fix', onClick: p.onOpen, primary: true };
    case 'updating':
      return { label: 'View progress', onClick: p.onOpen };
    case 'paused':
      return { label: 'Turn on', onClick: p.onToggleDisabled };
    default:
      return { label: 'Test', onClick: p.onTest };
  }
}

export function SourceCard(props: SourceCardProps) {
  const { source, agentCount, onOpen, onTest, onAddFiles, onRename, onToggleDisabled, onDelete } = props;
  const { health, counts } = source;
  const stop = (fn: () => void) => (e: React.MouseEvent) => {
    e.stopPropagation();
    fn();
  };
  const docs = documentCountLabel(counts);
  const reason = source.reason || HEALTH_HINT[health];
  const isProblem = health === 'broken' || health === 'attention';
  const action = primaryAction(health, props);
  const chip = backendLabel(source.knowledge_type);
  return (
    <BaseCard onClick={onOpen} className="flex flex-col p-5 gap-3">
      <div className="flex items-start justify-between gap-2">
        <h2 className="min-w-0 truncate text-body-text font-semibold" title={source.source_name || source.name}>
          {source.source_name || source.name}
        </h2>
        <Badge variant={HEALTH_BADGE[health]} size="sm" title={HEALTH_HINT[health]}>{HEALTH_LABEL[health]}</Badge>
      </div>
      <div className="space-y-0.5 text-sm text-steel">
        <p>{docs} · Updated {formatTimeAgo(source.modified || source.creation)}</p>
        {agentCount > 0 && <p>Used by {agentCount} {agentCount === 1 ? 'agent' : 'agents'}</p>}
        <p className={isProblem ? 'text-xs text-destructive' : 'text-xs'}>{reason}</p>
      </div>
      <div className="mt-auto flex items-center gap-2 pt-1">
        {action && (
          <Button size="sm" variant={action.primary ? 'default' : 'outline'} onClick={stop(action.onClick)}>
            {action.label}
          </Button>
        )}
        {chip && <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-micro text-steel">{chip}</span>}
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon" className="ml-auto" aria-label="More actions" title="More actions" onClick={(e) => e.stopPropagation()}>
              <MoreVertical className="w-4 h-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" onClick={(e) => e.stopPropagation()}>
            {onAddFiles && health !== 'empty' && (
              <DropdownMenuItem onClick={stop(onAddFiles)}><Plus className="w-4 h-4 mr-2" />Add content</DropdownMenuItem>
            )}
            {health !== 'ready' && <DropdownMenuItem onClick={stop(onTest)}><Search className="w-4 h-4 mr-2" />Test</DropdownMenuItem>}
            <DropdownMenuItem onClick={stop(onRename)}><Pencil className="w-4 h-4 mr-2" />Rename</DropdownMenuItem>
            <DropdownMenuItem onClick={stop(onToggleDisabled)}>
              {source.disabled ? <Play className="w-4 h-4 mr-2" /> : <Pause className="w-4 h-4 mr-2" />}
              {source.disabled ? 'Turn on' : 'Turn off'}
            </DropdownMenuItem>
            {onDelete && (
              <DropdownMenuItem onClick={stop(onDelete)} className="text-destructive focus:text-destructive">
                <Trash2 className="w-4 h-4 mr-2" />Delete
              </DropdownMenuItem>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </BaseCard>
  );
}
