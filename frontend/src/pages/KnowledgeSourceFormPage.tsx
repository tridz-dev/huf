import { useEffect, useState, useMemo, useCallback, useRef } from 'react';
import { useParams, useNavigate, useBlocker, useSearchParams, type Location } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodFormResolver } from '@/lib/forms/zodFormResolver';
import { Form } from '../components/ui/form';
import { toast } from 'sonner';
import {
  getKnowledgeSource,
  createKnowledgeSource,
  updateKnowledgeSource,
  rebuildIndex,
  getKnowledgeInputs,
  reprocessInput,
  deleteKnowledgeInput,
} from '../services/knowledgeApi';
import type { KnowledgeInputDoc } from '../types/knowledge.types';
import { getProviders } from '../services/providerApi';
import type { AIProvider } from '../types/agent.types';
import { getFrappeErrorMessage } from '../lib/frappe-error';
import { ErrorState } from '../components/ui/resource-state';
import { Button } from '../components/ui/button';
import { classifySourceLoadError, type SourceLoadError } from '../components/knowledge/sourceLoadError';
import { KnowledgeSourceHeader } from '../components/knowledge/KnowledgeSourceHeader';
import { GeneralTab } from '../components/knowledge/GeneralTab';
import { BasicsFields } from '../components/knowledge/form/BasicsFields';
import { KnowledgeSourceView } from '../components/knowledge/KnowledgeSourceView';
import {
  knowledgeSourceFormSchema,
  type KnowledgeSourceFormValues,
} from '../components/knowledge/types';

function parseAdvancedConfig(value: unknown): Record<string, unknown> {
  if (typeof value === 'string' && value.trim()) {
    try {
      return JSON.parse(value) as Record<string, unknown>;
    } catch {
      return {};
    }
  }
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  return {};
}

function stringifyAdvancedConfig(value: Record<string, unknown> | undefined): string {
  return JSON.stringify(value || {});
}
import type { KnowledgeSourceDoc } from '../types/knowledge.types';
import { createFormSubmitHandler, type TabFieldMapping } from '../utils/formValidation';
import { useSaveShortcut } from '../hooks/useSaveShortcut';
import { UnsavedChangesDialog } from '../components/UnsavedChangesDialog';
import { linkKnowledgeToAgent } from '../services/agentApi';
import { linkRoutes } from '@/lib/link-routes';

export { KnowledgeSourceFormPage };
export default KnowledgeSourceFormPage;

function mapDocToFormValues(doc: Partial<KnowledgeSourceDoc>): KnowledgeSourceFormValues {
  return {
    source_name: doc.source_name || '',
    description: doc.description || '',
    knowledge_type: doc.knowledge_type || 'sqlite_fts',
    scope: doc.scope || 'Site',
    storage_mode: doc.storage_mode || 'Frappe File',
    chunk_size: doc.chunk_size ?? 512,
    chunk_overlap: doc.chunk_overlap ?? 50,
    disabled: doc.disabled === 1,
    embedding_model: doc.embedding_model || '',
    vector_dimension: doc.vector_dimension ?? 1536,
    embedding_dimensions: doc.embedding_dimensions || undefined,
    embedding_provider: doc.embedding_provider || '',
    chroma_mode: doc.chroma_mode || 'File',
    chroma_host: doc.chroma_host || 'localhost',
    chroma_port: doc.chroma_port ?? 8000,
    chroma_ssl: doc.chroma_ssl === 1,
    pgvector_connection_mode: doc.pgvector_connection_mode || 'External PostgreSQL',
    pgvector_table_name: doc.pgvector_table_name || 'huf_knowledge_vectors',
    pgvector_distance_metric: doc.pgvector_distance_metric || 'cosine',
    pgvector_index_type: doc.pgvector_index_type || 'hnsw',
    pgvector_host: doc.pgvector_host || 'localhost',
    pgvector_port: doc.pgvector_port ?? 5432,
    pgvector_database: doc.pgvector_database || '',
    pgvector_user: doc.pgvector_user || '',
    pgvector_password: doc.pgvector_password || '',
    pgvector_sslmode: doc.pgvector_sslmode || 'prefer',
    advanced_config: parseAdvancedConfig(doc.advanced_config),
    ingestion_decision_policy: doc.ingestion_decision_policy || '',
    ingestion_decision_mode: doc.ingestion_decision_mode || 'Off',
    ingestion_tag_field: doc.ingestion_tag_field || '',
  };
}

function KnowledgeSourceFormPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const fromAgent = searchParams.get('agent');
  const autoOpenUpload = searchParams.get('upload') === '1';
  const isNew = id === 'new';
  const skipBlockRef = useRef(false);

  const settingsFields = Object.keys(mapDocToFormValues({}));
  const tabFieldMapping: TabFieldMapping = { settings: settingsFields };
  const tabLabels = { settings: 'Settings' };
  const activeTab = 'settings';

  const [loading, setLoading] = useState(!isNew);
  const [saving, setSaving] = useState(false);
  const [rebuilding, setRebuilding] = useState(false);
  const [addContentOpen, setAddContentOpen] = useState(false);
  const [loadError, setLoadError] = useState<SourceLoadError | null>(null);
  const [sourceDoc, setSourceDoc] = useState<KnowledgeSourceDoc | null>(null);
  const [providers, setProviders] = useState<AIProvider[]>([]);
  const [inputs, setInputs] = useState<KnowledgeInputDoc[]>([]);
  const [inputsLoading, setInputsLoading] = useState(false);
  const allowNavigationRef = useRef(false);

  const form = useForm<KnowledgeSourceFormValues>({
    resolver: zodFormResolver(knowledgeSourceFormSchema),
    defaultValues: mapDocToFormValues({}),
  });

  const isDirty = form.formState.isDirty;
  // Deliberately excludes `isNew` - a blank new-source form has nothing to
  // lose, so it shouldn't block navigation until the user actually changes something.
  const hasUnsavedChanges = isDirty;

  const shouldBlock = useCallback(
    ({ currentLocation, nextLocation }: { currentLocation: Location; nextLocation: Location }) => {
      if (skipBlockRef.current) {
        skipBlockRef.current = false;
        return false;
      }
      if (allowNavigationRef.current) return false;
      if (!hasUnsavedChanges) return false;
      return (
        currentLocation.pathname !== nextLocation.pathname ||
        currentLocation.search !== nextLocation.search
      );
    },
    [hasUnsavedChanges]
  );

  const blocker = useBlocker(shouldBlock);

  const loadSource = useCallback(
    async (name: string) => {
      try {
        const data = await getKnowledgeSource(name);
        setSourceDoc(data);
        setLoadError(null);
        const formValues = mapDocToFormValues(data);
        if (!form.formState.isDirty) form.reset(formValues);
      } catch (error) {
        console.error('Error loading knowledge source:', error);
        // Keep an already-loaded doc on background-poll failures; only a first
        // load failure replaces the page with a recoverable error state.
        setSourceDoc((prev) => {
          if (!prev) setLoadError(classifySourceLoadError(error));
          return prev;
        });
      }
    },
    [form],
  );

  const loadInputs = useCallback(
    async (name: string) => {
      setInputsLoading(true);
      try {
        const data = await getKnowledgeInputs(name);
        setInputs(data);
      } catch (error) {
        console.error('Error loading knowledge inputs:', error);
      } finally {
        setInputsLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    getProviders()
      .then((data) => setProviders(data as AIProvider[]))
      .catch((err) => console.error('Error loading providers:', err));
  }, []);

  useEffect(() => {
    if (id && !isNew) {
      Promise.all([loadSource(id), loadInputs(id)]).then(() => setLoading(false));
    } else if (isNew) {
      setLoading(false);
    }
  }, [id, isNew, loadSource, loadInputs]);

  // Poll source status + inputs while indexing/rebuilding is in flight.
  const IN_PROGRESS_SOURCE_STATUSES = useMemo(() => new Set(['Indexing', 'Rebuilding']), []);
  const IN_PROGRESS_INPUT_STATUSES = useMemo(() => new Set(['Pending', 'Processing']), []);
  const isSourceInProgress = !!sourceDoc && IN_PROGRESS_SOURCE_STATUSES.has(sourceDoc.status);
  const hasInProgressInput = inputs.some((input) => IN_PROGRESS_INPUT_STATUSES.has(input.status));
  const STATUS_POLL_INTERVAL_MS = 4000;

  useEffect(() => {
    if (isNew || !id) return;
    if (!isSourceInProgress && !hasInProgressInput) return;

    const intervalId = setInterval(() => {
      void Promise.all([loadSource(id), loadInputs(id)]);
    }, STATUS_POLL_INTERVAL_MS);

    return () => clearInterval(intervalId);
  }, [isNew, id, isSourceInProgress, hasInProgressInput, loadSource, loadInputs]);

  // After a freshly-created source redirects here with ?upload=1, open Add content.
  useEffect(() => {
    if (!isNew && id && autoOpenUpload) {
      setAddContentOpen(true);
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.delete('upload');
          return next;
        },
        { replace: true },
      );
    }
  }, [isNew, id, autoOpenUpload, setSearchParams]);

  const onSubmit = async (values: KnowledgeSourceFormValues) => {
    setSaving(true);
    try {
      const payload: Partial<KnowledgeSourceDoc> = {
        source_name: values.source_name,
        description: values.description || '',
        knowledge_type: values.knowledge_type,
        scope: values.scope,
        ingestion_decision_policy: values.ingestion_decision_policy || '',
        ingestion_decision_mode: values.ingestion_decision_mode || 'Off',
        ingestion_tag_field: values.ingestion_tag_field || '',
        storage_mode: values.storage_mode as KnowledgeSourceDoc['storage_mode'],
        chunk_size: values.chunk_size,
        chunk_overlap: values.chunk_overlap,
        disabled: values.disabled ? 1 : 0,
        embedding_model: values.embedding_model || '',
        vector_dimension: values.vector_dimension ?? 1536,
        embedding_dimensions: values.embedding_dimensions ?? 0,
        embedding_provider: values.embedding_provider || '',
        chroma_mode: values.chroma_mode,
        chroma_host: values.chroma_host || '',
        chroma_port: values.chroma_port ?? 8000,
        chroma_ssl: values.chroma_ssl ? 1 : 0,
        pgvector_connection_mode: values.pgvector_connection_mode,
        pgvector_table_name: values.pgvector_table_name || 'huf_knowledge_vectors',
        pgvector_distance_metric: values.pgvector_distance_metric,
        pgvector_index_type: values.pgvector_index_type,
        pgvector_host: values.pgvector_host || '',
        pgvector_port: values.pgvector_port ?? 5432,
        pgvector_database: values.pgvector_database || '',
        pgvector_user: values.pgvector_user || '',
        pgvector_password: values.pgvector_password || '',
        pgvector_sslmode: values.pgvector_sslmode,
        advanced_config: stringifyAdvancedConfig(values.advanced_config),
      };

      if (isNew) {
        const created = await createKnowledgeSource(payload);
        const formValues = mapDocToFormValues(created);
        form.reset(formValues);

        if (fromAgent) {
          const linkedRow = await linkKnowledgeToAgent(fromAgent, created.name);
          toast.success('Knowledge source created and linked to agent');
          allowNavigationRef.current = true;
          navigate(`${linkRoutes.agent(fromAgent)}#knowledge`, {
            state: { linkedKnowledge: linkedRow, showTab: 'knowledge' },
            replace: true,
          });
          return;
        }

        toast.success('Knowledge source created');
        setSourceDoc(created);
        allowNavigationRef.current = true;
        navigate(`/knowledge/${created.name}?upload=1`);
      } else if (id) {
        const updated = await updateKnowledgeSource(id, payload);
        toast.success('Knowledge source updated');
        setSourceDoc(updated);
        const formValues = mapDocToFormValues(updated);
        form.reset(formValues);

        if (updated.name && updated.name !== id) {
          skipBlockRef.current = true;
          navigate(`/knowledge/${encodeURIComponent(updated.name)}`, { replace: true });
          return;
        }
      }
    } catch (error) {
      console.error('Error saving knowledge source:', error);
      const msg = getFrappeErrorMessage(error);
      toast.error(msg || 'Failed to save knowledge source');
    } finally {
      setSaving(false);
    }
  };

  const handleFormSubmit = useMemo(
    () => createFormSubmitHandler(form, activeTab, tabFieldMapping, tabLabels, onSubmit),
    [form, activeTab, tabFieldMapping, tabLabels],
  );

  useSaveShortcut({
    onSave: handleFormSubmit,
    enabled: isNew || isDirty,
    isSubmitting: saving,
  });

  const handleRebuildIndex = async () => {
    if (!id || isNew) return;
    setRebuilding(true);
    try {
      await rebuildIndex(id);
      toast.success('Rebuild started');
      await Promise.all([loadSource(id), loadInputs(id)]);
    } catch (error) {
      const msg = getFrappeErrorMessage(error);
      toast.error(msg || 'Failed to start rebuild');
    } finally {
      setRebuilding(false);
    }
  };

  const handleToggleDisabled = async () => {
    if (!id || !sourceDoc) return;
    const next = sourceDoc.disabled === 1 ? 0 : 1;
    try {
      await updateKnowledgeSource(id, { disabled: next });
      toast.success(next ? 'Turned off. Agents cannot use this source.' : 'Turned on');
      await loadSource(id);
      form.setValue('disabled', next === 1);
    } catch (error) {
      toast.error(getFrappeErrorMessage(error) || 'Could not update this source');
    }
  };

  const handleSourceChanged = async () => {
    if (id && !isNew) await Promise.all([loadSource(id), loadInputs(id)]);
  };

  const runInputAction = async (action: () => Promise<void>, ok: string, fail: string) => {
    try {
      await action();
      toast.success(ok);
      if (id) await Promise.all([loadSource(id), loadInputs(id)]);
    } catch (error) {
      toast.error(getFrappeErrorMessage(error) || fail);
    }
  };
  const handleReprocessInput = (name: string) =>
    runInputAction(() => reprocessInput(name), 'Reprocessing started', 'Failed to reprocess document');
  const handleDeleteInput = (name: string) =>
    runInputAction(() => deleteKnowledgeInput(name), 'Document removed', 'Failed to remove document');

  const handleRenameCommit = async (name: string) => {
    if (!id || isNew) return;
    const trimmed = name.trim();
    try {
      const updated = await updateKnowledgeSource(id, { source_name: trimmed });
      setSourceDoc(updated);
      form.reset({ ...form.getValues(), source_name: updated.source_name ?? trimmed }, { keepDirtyValues: true });
      toast.success('Name updated');
    } catch (error) {
      toast.error(getFrappeErrorMessage(error) || 'Could not rename this source');
      form.setValue('source_name', sourceDoc?.source_name ?? '', { shouldDirty: false });
    }
  };
  const handleRenameCancel = () => {
    form.setValue('source_name', sourceDoc?.source_name ?? '', { shouldDirty: false });
  };

  const handleCancel = () => navigate(-1);

  if (!isNew && !sourceDoc && loadError && !loading) {
    return (
      <div className="h-full overflow-auto">
        <div className="mx-auto max-w-xl p-6">
          <ErrorState title={loadError.title} error={loadError.message} />
          <p className="mb-3 text-center text-xs text-steel">
            Source ID <code className="font-mono text-ink" data-testid="missing-source-id">{id}</code>
            {loadError.detail && <span className="block text-steel-soft">{loadError.detail}</span>}
          </p>
          <div className="flex justify-center gap-2">
            <Button variant="outline" size="sm" onClick={() => navigate('/knowledge')}>
              Back to library
            </Button>
            {id && (
              <Button
                size="sm"
                onClick={() => {
                  setLoading(true);
                  void Promise.all([loadSource(id), loadInputs(id)]).then(() => setLoading(false));
                }}
              >
                Retry
              </Button>
            )}
          </div>
        </div>
      </div>
    );
  }

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center">
        <div className="font-body text-steel-soft">Loading knowledge source...</div>
      </div>
    );
  }

  return (
    <div className="h-full overflow-auto">
      <div className="p-6 space-y-6 max-w-6xl mx-auto">
        {isNew || !sourceDoc || !id ? (
          <>
            <KnowledgeSourceHeader
              form={form}
              isNew
              disabled={false}
              saving={saving}
              rebuilding={false}
              fromAgent={fromAgent || undefined}
              onSave={handleFormSubmit}
              onCancel={fromAgent ? handleCancel : undefined}
              onRebuildIndex={handleRebuildIndex}
              onAddContent={() => undefined}
              onToggleDisabled={() => undefined}
            />
            <Form {...form}>
              <form onSubmit={handleFormSubmit} className="space-y-6">
                <BasicsFields form={form} showName />
                <GeneralTab form={form} providers={providers} />
              </form>
            </Form>
          </>
        ) : (
          <KnowledgeSourceView
            form={form}
            source={sourceDoc}
            providers={providers}
            inputs={inputs}
            inputsLoading={inputsLoading}
            dirty={isDirty}
            saving={saving}
            rebuilding={rebuilding}
            fromAgent={fromAgent || undefined}
            addOpen={addContentOpen}
            onAddOpenChange={setAddContentOpen}
            onSubmit={handleFormSubmit}
            onCancel={fromAgent ? handleCancel : undefined}
            onRebuildIndex={handleRebuildIndex}
            onToggleDisabled={handleToggleDisabled}
            onChanged={handleSourceChanged}
            onRenameCommit={handleRenameCommit}
            onRenameCancel={handleRenameCancel}
            onReprocessInput={handleReprocessInput}
            onDeleteInput={handleDeleteInput}
          />
        )}

        <UnsavedChangesDialog blocker={blocker} />
      </div>
    </div>
  );
}
