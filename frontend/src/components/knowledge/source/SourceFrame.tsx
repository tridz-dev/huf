import { useResourceAccess } from '@/hooks/permissions/useResourceAccess';
import { documentCountLabel } from '@/lib/knowledge/documentCount';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { History, PauseCircle, PlayCircle, Plug, Plus, RotateCcw, Settings, Trash2 } from 'lucide-react';
import type { UseFormReturn } from 'react-hook-form';
import { PageFrame } from '@/layouts/PageFrame';
import { Button } from '@/components/ui/button';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { InlineEditName } from '@/components/common/InlineEditName';
import { OverflowMenu, StatusSentence, type Tone } from '@/components/patterns';
import { deleteKnowledgeSource } from '@/services/knowledgeApi';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { ConfirmActionDialog } from '../import/ConfirmActionDialog';
import type { Health, InputCounts } from '../import/ingestionLabels';
import type { KnowledgeSourceFormValues } from '../types';
import { linkRoutes } from '@/lib/link-routes';

export interface SourceFrameProps {
  form: UseFormReturn<KnowledgeSourceFormValues>;
  knowledgeSource: string;
  sourceStatus?: string;
  /** Plain-language note about how search runs (e.g. exact scan on large embeddings). */
  searchNote?: string | null;
  disabled: boolean;
  rebuilding: boolean;
  counts: InputCounts;
  health: Health;
  importing: null | { label: string; done: number; total: number };
  /** Agents that use this source (names). */
  agents?: string[];
  onConnectAgent: () => void;
  /** Increment to open the delete confirm (Settings → Delete reuses it). */
  deleteRequest?: number;
  onAddContent: () => void;
  onOpenSettings: () => void;
  onOpenHistory: () => void;
  onRebuildIndex: () => void;
  onToggleDisabled: () => void;
  onReview: () => void;
  /** Persist an inline rename (Enter/blur). Should toast success/error. */
  onRenameCommit?: (name: string) => void | Promise<void>;
  /** Esc during an inline rename: restore the saved name. */
  onRenameCancel?: () => void;
  children: ReactNode;
}

const n = (v: number) => v.toLocaleString();

function UsedBy({ agents, onConnect }: { agents: string[]; onConnect: () => void }) {
  return (
    <Popover>
      <PopoverTrigger asChild>
        {/* TODO(DS: LinkedListPopover): replace this popover with the generic pattern. */}
        <Button type="button" variant="link" data-testid="used-by" className="h-auto p-0 text-inherit">
          used by {n(agents.length)} {agents.length === 1 ? 'agent' : 'agents'}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-64 p-2">
        <ul className="space-y-0.5">
          {agents.map((a) => (
            <li key={a}>
              <Link to={linkRoutes.agent(a)} className="block truncate rounded px-2 py-1.5 text-sm hover:bg-muted">
                {a}
              </Link>
            </li>
          ))}
        </ul>
        <Button type="button" variant="ghost" onClick={onConnect} className="mt-1 h-auto w-full justify-start px-2 py-1.5 text-sm font-normal text-signal-ink">
          Connect another agent
        </Button>
      </PopoverContent>
    </Popover>
  );
}

function StatusLine({
  counts,
  disabled,
  importing,
  agents,
  onReview,
  onConnectAgent,
  sourceStatus,
  indexing,
}: Pick<SourceFrameProps, 'counts' | 'disabled' | 'importing' | 'onReview' | 'onConnectAgent' | 'sourceStatus'> & { agents: string[]; indexing: boolean }) {
  if (counts.failed > 0) {
    return (
      <StatusSentence tone="attention" action={{ label: 'Review', onClick: onReview }}>
        <strong className="font-semibold text-ink">
          {n(counts.failed)} {counts.failed === 1 ? 'document needs' : 'documents need'} attention
        </strong>
      </StatusSentence>
    );
  }
  if (importing) {
    const found = importing.total > 0 ? `${n(importing.done)} of ${n(importing.total)}` : `${n(importing.done)} found so far`;
    return <StatusSentence tone="live" live parts={[importing.label || 'Importing', found]} />;
  }
  if (disabled) return <StatusSentence tone="off" parts={['Turned off']} />;
  if (sourceStatus === 'Error') {
    return <StatusSentence tone="attention" parts={['Not working', 'Search is unavailable. Open Settings to see why.']} />;
  }
  if (indexing) {
    const found = counts.total > 0 ? `${n(counts.ready)} of ${n(counts.total)} ready` : 'Preparing search';
    return <StatusSentence tone="live" live parts={['Updating', found]} />;
  }
  if (counts.total > 0) {
    return (
      <StatusSentence
        tone={'ready' as Tone}
        parts={[
          'Ready',
          documentCountLabel(counts),
          agents.length > 0 && <UsedBy key="used" agents={agents} onConnect={onConnectAgent} />,
        ]}
        action={agents.length === 0 ? { label: 'Connect to an agent', onClick: onConnectAgent } : undefined}
      />
    );
  }
  return <StatusSentence tone="off" parts={['No documents yet']} />;
}

export function SourceFrame(props: SourceFrameProps) {
  const { form, knowledgeSource, sourceStatus, disabled, rebuilding, counts, importing, children } = props;
  const agents = props.agents ?? [];
  const navigate = useNavigate();
  const [rebuildOpen, setRebuildOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const access = useResourceAccess('knowledge');
  const [deleting, setDeleting] = useState(false);
  const indexing = rebuilding || sourceStatus === 'Indexing' || sourceStatus === 'Rebuilding';
  const name = form.watch('source_name');
  const lastDelete = useRef(props.deleteRequest ?? 0);
  useEffect(() => {
    if ((props.deleteRequest ?? 0) !== lastDelete.current) {
      lastDelete.current = props.deleteRequest ?? 0;
      setDeleteOpen(true);
    }
  }, [props.deleteRequest]);

  const confirmDelete = async () => {
    setDeleting(true);
    try {
      await deleteKnowledgeSource(knowledgeSource);
      toast.success('Knowledge source deleted');
      navigate('/knowledge', { replace: true });
    } catch (error) {
      toast.error(getFrappeErrorMessage(error) || 'Could not delete this knowledge source');
      setDeleting(false);
    }
  };

  return (
    <>
      <PageFrame
        wrapMeta
        title={
          <InlineEditName
            value={name}
            onChange={(value) => form.setValue('source_name', value, { shouldDirty: true })}
            onCommit={props.onRenameCommit}
            onCancelEdit={props.onRenameCancel}
            placeholder="e.g. Product documentation"
            className="max-w-full"
            nested
          />
        }
        meta={
          <span>
          <StatusLine counts={counts} disabled={disabled} sourceStatus={sourceStatus} indexing={indexing} importing={importing} agents={agents} onReview={props.onReview} onConnectAgent={props.onConnectAgent} />
          {props.searchNote && <span className="mt-0.5 block text-xs text-steel" data-testid="search-note">{props.searchNote}</span>}
          </span>
        }
        actions={
          <>
            <Button type="button" size="sm" onClick={props.onAddContent} data-testid="add-content">
              <Plus className="mr-2 h-4 w-4" />
              Add content
            </Button>
            {access.canWrite && (
              <Button type="button" size="sm" variant="outline" onClick={props.onToggleDisabled} data-testid="toggle-disabled">
                {disabled ? <PlayCircle className="mr-2 h-4 w-4" /> : <PauseCircle className="mr-2 h-4 w-4" />}
                {disabled ? 'Turn on' : 'Turn off'}
              </Button>
            )}
            <OverflowMenu
              items={[
                { label: 'Settings', icon: Settings, onSelect: props.onOpenSettings },
                { label: 'History', icon: History, onSelect: props.onOpenHistory },
                { label: 'Connect to an agent', icon: Plug, onSelect: props.onConnectAgent },
                { label: 'Rebuild search index', icon: RotateCcw, disabled: indexing, onSelect: () => setRebuildOpen(true) },
                ...(access.canDelete ? [{ label: 'Delete', icon: Trash2, destructive: true, separated: true, onSelect: () => setDeleteOpen(true) }] : []),
              ]}
            />
          </>
        }
      >
        {children}
      </PageFrame>
      <ConfirmActionDialog
        open={rebuildOpen}
        onOpenChange={setRebuildOpen}
        title="Rebuild the search index?"
        description="We will read all documents again. This can take a while, and search may be slower until it finishes."
        confirmLabel="Rebuild"
        onConfirm={() => {
          setRebuildOpen(false);
          props.onRebuildIndex();
        }}
      />
      <ConfirmActionDialog
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        title="Delete this knowledge source?"
        description="This removes the source and all of its documents. Agents using it will lose access. This cannot be undone."
        confirmLabel="Delete source"
        destructive
        busy={deleting}
        onConfirm={confirmDelete}
      />
    </>
  );
}
