import { useResourceAccess } from '@/hooks/permissions/useResourceAccess';
import { useEffect, useState } from 'react';
import { BookOpen } from 'lucide-react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { toast } from 'sonner';
import { PageFrame } from '@/layouts/PageFrame';
import { FilterBar, GridView, LoadMoreButton, EmptyState } from '../components/dashboard';
import { useLibrary } from '../components/knowledge/library/useLibrary';
import { LibrarySummaryBar } from '../components/knowledge/library/LibrarySummaryBar';
import type { LibrarySort } from '../services/knowledge/libraryApi';
import { deleteKnowledgeSource, updateKnowledgeSource } from '../services/knowledgeApi';
import { getFrappeErrorMessage } from '../lib/frappe-error';
import { CreateSourceDialog } from '../components/knowledge/create/CreateSourceDialog';
import { ConfirmActionDialog } from '../components/knowledge/import/ConfirmActionDialog';
import { AddContentDialog } from '../components/knowledge/import/AddContentDialog';
import { SourceCard } from '../components/knowledge/library/SourceCard';
import { LibraryEmptyState } from '../components/knowledge/library/LibraryEmptyState';
import { RenameSourceDialog } from '../components/knowledge/library/RenameSourceDialog';
import { KnowledgeTabs } from '../components/knowledge/KnowledgeTabs';
import { useProblemCount } from '../components/knowledge/problems/useProblems';
import { useLibraryStats } from '../components/knowledge/library/useLibraryStats';
import { Input } from '@/components/ui/input';
import { ErrorState } from '@/components/ui/resource-state';
import { KnowledgeTabs } from '../components/knowledge/overview/KnowledgeTabs';
import { HEALTH_LABEL, type SourceHealth } from '../components/agent/knowledge/sourceHealth';
import type { KnowledgeSourceDoc } from '../types/knowledge.types';

const HEALTH_FILTERS = [
  { label: 'All status', value: 'all' },
  ...(Object.keys(HEALTH_LABEL) as SourceHealth[]).map((k) => ({ label: HEALTH_LABEL[k], value: k })),
];

export { KnowledgeSourcesPage };
export default KnowledgeSourcesPage;

function KnowledgeSourcesPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const access = useResourceAccess('knowledge');
  const [createTab, setCreateTab] = useState<'upload' | 'storage'>('upload');
  const createRequested = searchParams.get('new') === '1';
  const createOpen = createRequested && access.canCreate;
  const openCreate = () =>
    setSearchParams((p) => {
      const n = new URLSearchParams(p);
      n.set('new', '1');
      return n;
    });
  const setCreateOpen = (o: boolean) => {
    if (o) return openCreate();
    setSearchParams((p) => {
      const n = new URLSearchParams(p);
      n.delete('new');
      n.delete('agent');
      return n;
    }, { replace: true });
  };
  const [deleteTarget, setDeleteTarget] = useState<KnowledgeSourceDoc | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [typedName, setTypedName] = useState('');
  const [addTarget, setAddTarget] = useState<KnowledgeSourceDoc | null>(null);
  const [renameTarget, setRenameTarget] = useState<KnowledgeSourceDoc | null>(null);
  const [renaming, setRenaming] = useState(false);
  const [health, setHealth] = useState<SourceHealth | 'all'>('all');
  const [sort, setSort] = useState<LibrarySort>('attention');
  const [searchInput, setSearchInput] = useState('');
  const [search, setSearch] = useState('');
  const [statsKey, setStatsKey] = useState(0);

  useEffect(() => {
    const t = setTimeout(() => setSearch(searchInput.trim()), 300);
    return () => clearTimeout(t);
  }, [searchInput]);

  const { items: sources, summary, hasMore, initialLoading, loadingMore, total, error, reload, loadMore } =
    useLibrary({ search, health, sort });
  const { agentsFor } = useLibraryStats(`${statsKey}:${sources.length}`);
  const countsFor = (name: string) => sources.find((x) => x.name === name)?.counts ?? { total: 0, indexed: 0, pending: 0, failed: 0 };
  const problemCount = useProblemCount(true);
  const filtered = !!search || health !== 'all';
  const reset = reload;

  // `/knowledge?q=...` (command palette `/knowledge <query>`) opens the library already filtered.
  const urlQuery = searchParams.get('q');
  useEffect(() => { if (urlQuery) setSearchInput(urlQuery); }, [urlQuery]);

  const toggleDisabled = async (src: KnowledgeSourceDoc) => {
    try {
      await updateKnowledgeSource(src.name, { disabled: src.disabled ? 0 : 1 });
      toast.success(src.disabled ? 'Turned on' : 'Turned off');
      await reset();
    } catch (e) {
      toast.error(getFrappeErrorMessage(e) || 'Could not update this knowledge source');
    }
  };

  return (
    <PageFrame
      tabs={<KnowledgeTabs active="sources" />}
      filters={
        <FilterBar
          searchPlaceholder="Search knowledge sources..."
          searchValue={searchInput}
          onSearchChange={setSearchInput}
          filters={[
            {
              label: 'Status',
              value: health,
              options: HEALTH_FILTERS,
              onChange: (value: string) => setHealth(value as SourceHealth | 'all'),
            },
          ]}
        />
      }
    >
      <KnowledgeTabs problems={problemCount} />
      {error && !initialLoading && (
        <ErrorState
          title="Could not load your knowledge sources"
          error={error.message || 'Check your connection and try again.'}
          onRetry={() => void reset()}
        />
      )}
      {summary && !error && summary.total > 0 && (
        <div className="mb-4">
          <LibrarySummaryBar summary={summary} health={health} sort={sort} onHealth={setHealth} onSort={setSort} />
        </div>
      )}
      <GridView
        items={error ? [] : sources}
        columns={{ sm: 1, md: 2, lg: 3 }}
        loading={initialLoading}
        emptyState={
          error ? null : filtered ? (
            <EmptyState
              variant="no-results"
              icon={BookOpen}
              title="No knowledge sources found"
              filterTerm={search}
              secondaryAction={{
                label: 'Clear filters',
                onClick: () => {
                  setSearchInput('');
                  setHealth('all');
                },
              }}
            />
          ) : (
            <LibraryEmptyState canCreate={access.canCreate} onUpload={openCreate} onConnect={() => { setCreateTab('storage'); openCreate(); }} />
          )
        }
        renderItem={(source) => (
          <SourceCard
            source={source}
            agentCount={agentsFor(source.name)}
            onOpen={() => navigate(`/knowledge/${source.name}`)}
            onTest={() => navigate(`/knowledge/${encodeURIComponent(source.name)}/test`)}
            onAddFiles={access.canCreate ? () => setAddTarget(source) : undefined}
            onRename={() => setRenameTarget(source)}
            onToggleDisabled={() => void toggleDisabled(source)}
            onDelete={access.canDelete ? () => {
              setTypedName('');
              setDeleteTarget(source);
            } : undefined}
          />
        )}
        keyExtractor={(source) => source.name}
      />
      <LoadMoreButton
        hasMore={hasMore}
        loading={loadingMore}
        onLoadMore={loadMore}
        disabled={initialLoading}
      />
      {!hasMore && sources.length > 0 && (
        <div className="text-center py-4 text-sm font-body text-steel">
          {total !== undefined
            ? `Showing all ${total} knowledge ${total === 1 ? 'source' : 'sources'}`
            : 'No more knowledge sources to load'}
        </div>
      )}
      <CreateSourceDialog initialAddTab={createTab} open={createOpen} onOpenChange={setCreateOpen} agent={searchParams.get('agent')} />
      <ConfirmActionDialog
        open={deleteTarget !== null}
        onOpenChange={(o) => !o && setDeleteTarget(null)}
        title={`Delete "${deleteTarget?.source_name || deleteTarget?.name}"?`}
        description={
          <>
            This removes the source and all of its documents. Agents using it will lose access. This cannot be undone.
            {deleteTarget && countsFor(deleteTarget.name).total > 0 && (
              <Input
                className="mt-3"
                placeholder={`Type "${deleteTarget.source_name || deleteTarget.name}" to confirm`}
                value={typedName}
                onChange={(e) => setTypedName(e.target.value)}
              />
            )}
          </>
        }
        confirmDisabled={
          !!deleteTarget &&
          countsFor(deleteTarget.name).total > 0 &&
          typedName.trim() !== (deleteTarget.source_name || deleteTarget.name)
        }
        confirmLabel="Delete source"
        destructive
        busy={deleting}
        onConfirm={async () => {
          if (!deleteTarget) return;
          setDeleting(true);
          try {
            await deleteKnowledgeSource(deleteTarget.name);
            toast.success('Knowledge source deleted');
            setDeleteTarget(null);
            await reset();
          } catch (e) {
            toast.error(getFrappeErrorMessage(e) || 'Could not delete this knowledge source');
          } finally {
            setDeleting(false);
          }
        }}
      />
      {addTarget && (
        <AddContentDialog
          open
          onOpenChange={(o) => !o && setAddTarget(null)}
          knowledgeSource={addTarget.name}
          sourceLabel={addTarget.source_name || addTarget.name}
          onStarted={() => {
            const n = addTarget.name;
            setAddTarget(null);
            navigate(`/knowledge/${n}`);
          }}
          onInputAdded={() => {
            setAddTarget(null);
            setStatsKey((k) => k + 1);
          }}
        />
      )}
      <RenameSourceDialog
        open={renameTarget !== null}
        initial={renameTarget?.source_name || renameTarget?.name || ''}
        busy={renaming}
        onOpenChange={(o) => !o && setRenameTarget(null)}
        onSave={async (name) => {
          if (!renameTarget) return;
          setRenaming(true);
          try {
            await updateKnowledgeSource(renameTarget.name, { source_name: name });
            setRenameTarget(null);
            await reset();
          } catch (e) {
            toast.error(getFrappeErrorMessage(e) || 'Could not rename this knowledge source');
          } finally {
            setRenaming(false);
          }
        }}
      />
    </PageFrame>
  );
}
