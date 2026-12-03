import { useCallback, useEffect, useRef, useState } from 'react';
import type { UseFormReturn } from 'react-hook-form';
import type { AIProvider } from '@/types/agent.types';
import type { KnowledgeInputDoc, KnowledgeSourceDoc } from '@/types/knowledge.types';
import { getImportOptions, type ImportOptions } from '@/services/knowledgeApi';
import { Checklist } from '@/components/patterns';
import { useResourceAccess } from '@/hooks/permissions/useResourceAccess';
import { getAgentsForSource } from '@/services/knowledge/usageApi';
import { AddContentDialog } from './import/AddContentDialog';
import { ConnectAgentDialog } from './journey/ConnectAgentDialog';
import { checklistArmed, checklistDismissed, setChecklistArmed, setChecklistDismissed } from './source/checklistState';
import { IngestionProblemsSheet } from './import/IngestionProblemsSheet';
import type { SourceFilter } from './import/docFilter';
import { SourceAskResults, useSourceAsk } from './source/SourceAskResults';
import { SourceDocuments } from './source/SourceDocuments';
import { SourceFrame } from './source/SourceFrame';
import { SourceHistorySheet } from './source/SourceHistorySheet';
import { SourceImportProgress } from './source/SourceImportProgress';
import { SourceSettingsSheet } from './source/SourceSettingsSheet';
import { SourceToolbar } from './source/SourceToolbar';
import { useKnowledgeOverview } from './useKnowledgeOverview';
import type { KnowledgeSourceFormValues } from './types';

interface KnowledgeSourceViewProps {
  form: UseFormReturn<KnowledgeSourceFormValues>;
  source: KnowledgeSourceDoc;
  providers: AIProvider[];
  inputs: KnowledgeInputDoc[];
  inputsLoading: boolean;
  dirty: boolean;
  saving: boolean;
  rebuilding: boolean;
  fromAgent?: string;
  addOpen: boolean;
  onAddOpenChange: (open: boolean) => void;
  onSubmit: () => void;
  onCancel?: () => void;
  onRebuildIndex: () => void;
  onToggleDisabled: () => void;
  /** Refetch source + inputs (never saves the source). */
  onChanged: () => void;
  onRenameCommit?: (name: string) => void | Promise<void>;
  onRenameCancel?: () => void;
  onReprocessInput: (name: string) => Promise<void> | void;
  onDeleteInput: (name: string) => Promise<void> | void;
}

/** Existing-source page: one tabless resource page composed from the DS patterns. */
export function KnowledgeSourceView(props: KnowledgeSourceViewProps) {
  const { form, source, inputs } = props;
  const access = useResourceAccess('knowledge');
  const overview = useKnowledgeOverview(source.name, source, inputs);
  const { counts } = overview;
  const ask = useSourceAsk(source);
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState<SourceFilter>('all');
  const [shown, setShown] = useState<string | null>(null);
  const [problemsFor, setProblemsFor] = useState<string | null>(null);
  const [progress, setProgress] = useState<{ label: string; done: number; total: number } | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [deleteRequest, setDeleteRequest] = useState(0);
  const [connectOpen, setConnectOpen] = useState(false);
  const [importOptions, setImportOptions] = useState<ImportOptions | null>(null);
  const [checklistOn, setChecklistOn] = useState(() => checklistArmed(source.name) && !checklistDismissed(source.name));
  const askRef = useRef<HTMLInputElement>(null);
  const [dropped, setDropped] = useState<File[]>([]);
  const [addTab, setAddTab] = useState<'upload' | 'storage'>('upload');
  const [agents, setAgents] = useState<string[]>([]);
  const ingestion = shown ?? overview.active;
  const hasDocs = counts.total > 0 || !!ingestion;
  const searching = query.trim() !== '' && (ask.asked !== '' || ask.searching);

  const loadAgents = useCallback(() => {
    getAgentsForSource(source.name)
      .then(setAgents)
      .catch(() => undefined);
  }, [source.name]);
  useEffect(() => {
    loadAgents();
  }, [loadAgents]);
  useEffect(() => {
    let alive = true;
    getImportOptions(source.name)
      .then((o) => alive && setImportOptions(o))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [source.name]);

  const submitAsk = () => void ask.run(query);
  const changeQuery = (v: string) => {
    setQuery(v);
    if (!v.trim()) ask.clear();
  };
  const openAdd = (tab: 'upload' | 'storage') => {
    setAddTab(tab);
    props.onAddOpenChange(true);
  };
  const dismissChecklist = () => {
    setChecklistDismissed(source.name);
    setChecklistOn(false);
  };
  const showChecklist = checklistOn && counts.total > 0 && !ingestion;
  const asked = ask.asked !== '';

  return (
    <>
      <SourceFrame
        form={form}
        knowledgeSource={source.name}
        sourceStatus={source.status}
        searchNote={source.search_note}
        disabled={source.disabled === 1}
        rebuilding={props.rebuilding}
        counts={counts}
        health={overview.health}
        importing={progress}
        agents={agents}
        onConnectAgent={() => setConnectOpen(true)}
        deleteRequest={deleteRequest}
        onRenameCommit={props.onRenameCommit}
        onRenameCancel={props.onRenameCancel}
        onAddContent={() => openAdd('upload')}
        onOpenSettings={() => setSettingsOpen(true)}
        onOpenHistory={() => setHistoryOpen(true)}
        onRebuildIndex={props.onRebuildIndex}
        onToggleDisabled={props.onToggleDisabled}
        onReview={() => {
          setQuery('');
          ask.clear();
          setFilter('attention');
        }}
      >
        <div className="space-y-4" data-testid="source-page">
          <SourceToolbar
            query={query}
            onQueryChange={changeQuery}
            onSubmit={submitAsk}
            filter={filter}
            onFilterChange={setFilter}
            counts={counts}
            hasDocs={hasDocs}
            askRef={askRef}
          />
          {showChecklist && (
            <Checklist
              onDismiss={dismissChecklist}
              items={[
                { label: 'Documents added', done: true },
                { label: 'Try a question', done: asked, onClick: () => askRef.current?.focus() },
                { label: 'Connect to an agent', done: agents.length > 0, onClick: () => setConnectOpen(true) },
              ]}
            />
          )}
          {searching ? (
            <SourceAskResults
              asked={ask.asked}
              searching={ask.searching}
              results={ask.results}
              error={ask.error}
              blocked={ask.blocked}
              onClear={() => changeQuery('')}
              onOpenDocument={() => changeQuery('')}
            />
          ) : (
            <SourceDocuments
              knowledgeSource={source.name}
              inputs={inputs}
              loading={props.inputsLoading}
              counts={counts}
              filter={filter}
              onFilterChange={setFilter}
              slot={
                ingestion ? (
                  <SourceImportProgress
                    key={ingestion}
                    ingestion={ingestion}
                    onProgress={setProgress}
                    onViewDetails={setProblemsFor}
                    onFinished={() => {
                      if (!checklistDismissed(source.name)) {
                        setChecklistArmed(source.name);
                        setChecklistOn(true);
                      }
                      setShown(null);
                      setProgress(null);
                      overview.refresh();
                      props.onChanged();
                    }}
                  />
                ) : undefined
              }
              onAddContent={openAdd}
              importOptions={importOptions}
              onFiles={(files) => {
                setDropped(files);
                openAdd('upload');
              }}
              onRetried={(ing) => {
                if (ing) setShown(ing);
                overview.refresh();
                props.onChanged();
              }}
              onBulkDeleted={() => {
                overview.refresh();
                props.onChanged();
              }}
              onReprocess={props.onReprocessInput}
              onRemove={props.onDeleteInput}
            />
          )}
        </div>
      </SourceFrame>
      <IngestionProblemsSheet
        ingestion={problemsFor}
        onOpenChange={(o) => !o && setProblemsFor(null)}
        onRetried={() => {
          setShown(problemsFor);
          overview.refresh();
        }}
      />
      <AddContentDialog
        open={props.addOpen}
        onOpenChange={(o) => {
          if (!o) setDropped([]);
          props.onAddOpenChange(o);
        }}
        knowledgeSource={source.name}
        sourceLabel={source.source_name}
        initialTab={addTab}
        initialFiles={dropped}
        onInputAdded={() => {
          overview.refresh();
          props.onChanged();
        }}
        onStarted={(name) => {
          setDropped([]);
          setShown(name);
          overview.refresh();
          props.onChanged();
        }}
      />
      <SourceSettingsSheet
        open={settingsOpen}
        onOpenChange={setSettingsOpen}
        form={form}
        source={source}
        providers={props.providers}
        documentCount={counts.total}
        dirty={props.dirty}
        saving={props.saving}
        onSave={props.onSubmit}
        canWrite={access.canWrite}
        onDelete={() => {
          setSettingsOpen(false);
          setDeleteRequest((r) => r + 1);
        }}
      />
      <SourceHistorySheet
        open={historyOpen}
        onOpenChange={setHistoryOpen}
        knowledgeSource={source.name}
        refreshKey={overview.bump}
      />
      <ConnectAgentDialog
        open={connectOpen}
        onOpenChange={setConnectOpen}
        knowledgeSource={source.name}
        onConnected={loadAgents}
      />
    </>
  );
}
