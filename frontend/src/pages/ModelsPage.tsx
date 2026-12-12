import { useResourceAccess } from '@/hooks/permissions/useResourceAccess';
import { decisionDeploymentActions, isDecisionOnly, modalityFilter, parseModalityBadges } from '@/utils/modelModality';
import { Cpu, Settings, Loader2, DollarSign, Trash2 } from 'lucide-react';
import { Button } from '../components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../components/ui/dialog';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '../components/ui/alert-dialog';
import { Input } from '../components/ui/input';
import { Label } from '../components/ui/label';
import { Switch } from '../components/ui/switch';
import { RadioGroup, RadioGroupItem } from '../components/ui/radio-group';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '../components/ui/select';
import { PageFrame } from '@/layouts/PageFrame';
import { ProviderModelTabs } from '@/components/settings/ProviderModelTabs';
import { FilterBar, GridView, ItemCard, LoadMoreButton, EmptyState } from '../components/dashboard';
import { useInfiniteScroll } from '../hooks/useInfiniteScroll';
import {
  getModels,
  getEffectivePricing,
  getModel,
  updateModel,
  createModel,
  deleteModel,
  getProviders,
  getModalityOptions,
  buildProviderNameMap,
  resolveProviderName,
} from '../services/providerApi';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { toast } from 'sonner';
import type { AIModel, AIProvider, PriceSource } from '../types/agent.types';
import { useTimeAgo } from '@/utils/time';
import { LinkFieldControl } from '../components/ui/link-field-control';
import { MultiSelectCombobox } from '../components/ui/multi-select-combobox';
import { linkRoutes } from '../lib/link-routes';
import { useSaveShortcut } from '@/hooks/useSaveShortcut';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { EffectivePricePanel } from '@/components/settings/EffectivePricePanel';
import { ModelsHeaderActions } from '@/components/ModelsHeaderActions';

interface ModelsPageProps {
  addModelKey?: number;
}

interface ModelFormData {
  model_name: string;
  provider: string;
  modalities: string[];
  price_source: PriceSource;
  input_cost_per_1m_tokens: string;
  output_cost_per_1m_tokens: string;
  cached_input_cost_per_1m_tokens: string;
  cached_input_write_cost_per_1m_tokens: string;
  disable_ask_user: boolean;
  disable_rich_elements: boolean;
  disable_document_artifacts: boolean;
}

const emptyFormData: ModelFormData = {
  model_name: '',
  provider: '',
  modalities: [],
  price_source: 'Automatic',
  input_cost_per_1m_tokens: '',
  output_cost_per_1m_tokens: '',
  cached_input_cost_per_1m_tokens: '',
  cached_input_write_cost_per_1m_tokens: '',
  disable_ask_user: false,
  disable_rich_elements: false,
  disable_document_artifacts: false,
};

function formatPricingSummary(model: AIModel): string | null {
  if (model.use_custom_pricing !== 1) return null;
  const input = model.input_cost_per_1m_tokens;
  const output = model.output_cost_per_1m_tokens;
  if (input == null && output == null) return 'Custom pricing';
  const parts: string[] = [];
  if (input != null) parts.push(`In $${input}/1M`);
  if (output != null) parts.push(`Out $${output}/1M`);
  return parts.join(' · ');
}

export function ModelsPage({ addModelKey }: ModelsPageProps) {
  const [searchParams, setSearchParams] = useSearchParams();
  const configureHandledRef = useRef(false);
  const [providers, setProviders] = useState<AIProvider[]>([]);
  const [modalityOptions, setModalityOptions] = useState<string[]>([]);
  const [configureModalOpen, setConfigureModalOpen] = useState(false);
  const [selectedModel, setSelectedModel] = useState<AIModel | null>(null);
  const [isEditing, setIsEditing] = useState(false);
  const [litellmVersion, setLitellmVersion] = useState<string | null>(null);
  const [genaiSyncedAt, setGenaiSyncedAt] = useState<string | null>(null);
  const [modelsdevSyncedAt, setModelsdevSyncedAt] = useState<string | null>(null);
  const [loadingModel, setLoadingModel] = useState(false);
  const [saving, setSaving] = useState(false);
  const [formData, setFormData] = useState<ModelFormData>(emptyFormData);
  const [deleteTarget, setDeleteTarget] = useState<AIModel | null>(null);
  const access = useResourceAccess('model');
  const [deleting, setDeleting] = useState(false);

  const genaiSyncedAgo = useTimeAgo(genaiSyncedAt);
  const modelsdevSyncedAgo = useTimeAgo(modelsdevSyncedAt);

  const priceSourceOptions: Array<{ value: PriceSource; id: string; label: string; description: string }> = [
    {
      value: 'Automatic',
      id: 'automatic',
      label: 'Automatic',
      description:
        "genai-prices list when available and fresh, otherwise LiteLLM's bundled list, then the models.dev list if neither knows the model",
    },
    {
      value: 'genai-prices',
      id: 'genai',
      label: 'genai-prices list',
      description: `Curated community price list, synced daily${
        genaiSyncedAt ? ` · last synced ${genaiSyncedAgo}` : ''
      }`,
    },
    {
      value: 'models.dev',
      id: 'modelsdev',
      label: 'models.dev list',
      description: `Community model catalogue used by opencode, synced daily${
        modelsdevSyncedAt ? ` · last synced ${modelsdevSyncedAgo}` : ''
      }`,
    },
    {
      value: 'LiteLLM',
      id: 'litellm',
      label: 'LiteLLM bundled list',
      description: `Prices shipped with LiteLLM${litellmVersion ? ` v${litellmVersion}` : ''}`,
    },
    {
      value: 'Custom',
      id: 'custom',
      label: 'Custom prices',
      description:
        "Use the prices below (USD per 1M tokens), e.g. for negotiated rates or models the lists don't know. An amount billed by the provider still takes priority.",
    },
  ];

  const providerMap = useMemo(() => buildProviderNameMap(providers), [providers]);

  const {
    items: models,
    hasMore,
    initialLoading,
    loadingMore,
    search,
    setSearch,
    filters,
    setFilter,
    loadMore,
    total,
    reset,
    error,
  } = useInfiniteScroll<
    { provider?: string; modality?: string; page?: number; limit?: number; start?: number; search?: string },
    AIModel
  >({
    fetchFn: async (params) => {
      const response = await getModels({
        page: params.page,
        limit: params.limit,
        start: params.start,
        search: params.search,
        provider: params.provider && params.provider !== 'all' ? params.provider : undefined,
        modality: params.modality && params.modality !== 'all' ? params.modality : undefined,
      });

      if (Array.isArray(response)) {
        return {
          data: response,
          hasMore: false,
          total: response.length,
        };
      }

      return {
        data: response.items,
        hasMore: response.hasMore,
        total: response.total,
      };
    },
    initialParams: {},
    pageSize: 12,
    debounceMs: 300,
    autoLoad: true,
  });

  const editedModelName = isEditing ? selectedModel?.name : undefined;
  useEffect(() => {
    if (!editedModelName) {
      setLitellmVersion(null);
      setGenaiSyncedAt(null);
      setModelsdevSyncedAt(null);
      return;
    }
    let cancelled = false;
    getEffectivePricing(editedModelName)
      .then((result) => {
        if (!cancelled) {
          setLitellmVersion(result?.litellm_version ? String(result.litellm_version).replace(/^v/, '') : null);
          setGenaiSyncedAt(result?.genai_synced_at ?? null);
          setModelsdevSyncedAt(result?.modelsdev_synced_at ?? null);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setLitellmVersion(null);
          setGenaiSyncedAt(null);
          setModelsdevSyncedAt(null);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [editedModelName]);

  useEffect(() => {
    getProviders().then((data) => {
      if (Array.isArray(data)) {
        setProviders(data);
      } else {
        setProviders(data.items);
      }
    }).catch((fetchError) => {
      console.error('Error fetching providers:', fetchError);
    });

    getModalityOptions().then((options) => {
      setModalityOptions(options);
    }).catch((fetchError) => {
      console.error('Error fetching modality options:', fetchError);
    });
  }, []);

  useEffect(() => {
    if (error) {
      toast.error('Failed to load models', {
        description: error.message || 'An error occurred while fetching models. Please try again.',
        duration: 5000,
      });
    }
  }, [error]);

  const handleAddModel = () => {
    setSelectedModel(null);
    setIsEditing(false);
    setFormData(emptyFormData);
    setConfigureModalOpen(true);
  };

  useEffect(() => {
    if (addModelKey && addModelKey > 0) {
      handleAddModel();
    }
  }, [addModelKey]);

  const handleConfigure = async (model: AIModel) => {
    setSelectedModel(model);
    setIsEditing(true);
    setConfigureModalOpen(true);
    setLoadingModel(true);

    try {
      const details = await getModel(model.name);
      setFormData({
        model_name: details.model_name || '',
        provider: details.provider || '',
        modalities: details.modalities
          ? details.modalities.split(',').map((m) => m.trim()).filter(Boolean)
          : [],
        price_source: details.use_custom_pricing === 1 ? 'Custom' : details.price_source || 'Automatic',
        input_cost_per_1m_tokens:
          details.input_cost_per_1m_tokens != null ? String(details.input_cost_per_1m_tokens) : '',
        output_cost_per_1m_tokens:
          details.output_cost_per_1m_tokens != null ? String(details.output_cost_per_1m_tokens) : '',
        cached_input_cost_per_1m_tokens:
          details.cached_input_cost_per_1m_tokens // 0 = not set (billed at input rate)
            ? String(details.cached_input_cost_per_1m_tokens)
            : '',
        cached_input_write_cost_per_1m_tokens:
          details.cached_input_write_cost_per_1m_tokens
            ? String(details.cached_input_write_cost_per_1m_tokens)
            : '',
        disable_ask_user: details.disable_ask_user === 1,
        disable_rich_elements: details.disable_rich_elements === 1,
        disable_document_artifacts: details.disable_document_artifacts === 1,
      });
    } catch (loadError) {
      toast.error('Failed to load model details');
      console.error(loadError);
    } finally {
      setLoadingModel(false);
    }
  };

  useEffect(() => {
    const configureId = searchParams.get('configure');
    if (!configureId || configureHandledRef.current) {
      return;
    }

    configureHandledRef.current = true;
    let cancelled = false;

    const openFromDeepLink = async () => {
      try {
        const listMatch = models.find((model) => model.name === configureId);
        if (listMatch) {
          await handleConfigure(listMatch);
        } else {
          const details = await getModel(configureId);
          await handleConfigure(details);
        }
      } catch (loadError) {
        if (!cancelled) {
          toast.error('Failed to open model configuration');
          console.error(loadError);
        }
      } finally {
        if (!cancelled) {
          setSearchParams({}, { replace: true });
        }
      }
    };

    openFromDeepLink();

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const buildModelPayload = () => {
    const payload: Record<string, unknown> = {
      model_name: formData.model_name.trim(),
      provider: formData.provider,
      modalities: formData.modalities.join(','),
      price_source: formData.price_source,
      use_custom_pricing: formData.price_source === 'Custom' ? 1 : 0,
      disable_ask_user: formData.disable_ask_user ? 1 : 0,
      disable_rich_elements: formData.disable_rich_elements ? 1 : 0,
      disable_document_artifacts: formData.disable_document_artifacts ? 1 : 0,
    };

    if (formData.price_source === 'Custom') {
      const parseRate = (raw: string): number | null => {
        const trimmed = raw.trim();
        if (!trimmed) return null;
        const value = parseFloat(trimmed);
        return Number.isFinite(value) ? value : null;
      };
      payload.input_cost_per_1m_tokens = parseRate(formData.input_cost_per_1m_tokens) ?? 0;
      payload.output_cost_per_1m_tokens = parseRate(formData.output_cost_per_1m_tokens) ?? 0;
      // Blank cache rates are stored empty so they are billed at the input rate; 0 is treated the same as blank.
      payload.cached_input_cost_per_1m_tokens = parseRate(formData.cached_input_cost_per_1m_tokens);
      payload.cached_input_write_cost_per_1m_tokens = parseRate(
        formData.cached_input_write_cost_per_1m_tokens,
      );
    }

    return payload;
  };

  const handleSave = async () => {
    if (!formData.model_name.trim()) {
      toast.error('Model name is required');
      return;
    }
    if (!formData.provider) {
      toast.error('Provider is required');
      return;
    }

    setSaving(true);
    try {
      const payload = buildModelPayload();
      if (isEditing && selectedModel) {
        await updateModel(selectedModel.name, payload);
        toast.success('Model updated successfully');
      } else {
        await createModel(payload);
        toast.success('Model created successfully');
      }
      setConfigureModalOpen(false);
      reset();
    } catch (saveError) {
      toast.error(`Failed to ${isEditing ? 'update' : 'create'} model`);
      console.error(saveError);
    } finally {
      setSaving(false);
    }
  };

  useSaveShortcut({
    onSave: handleSave,
    enabled: configureModalOpen && !loadingModel,
    isSubmitting: saving,
    allowInDialog: true,
  });

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await deleteModel(deleteTarget.name);
      toast.success('Model deleted');
      setDeleteTarget(null);
      reset();
    } catch (deleteError) {
      toast.error('Failed to delete model', {
        description: getFrappeErrorMessage(deleteError),
        duration: 8000,
      });
      console.error(deleteError);
    } finally {
      setDeleting(false);
    }
  };

  const isFiltered = !!search || (filters.provider && filters.provider !== 'all') || (filters.modality && filters.modality !== 'all');

  return (
    <PageFrame
      title="Models"
      actions={<ModelsHeaderActions />}
      filters={
        <FilterBar
          searchPlaceholder="Search models..."
          searchValue={search}
          onSearchChange={setSearch}
          filters={[
            {
              label: 'Provider',
              value: filters.provider || 'all',
              options: [
                { label: 'All providers', value: 'all' },
                ...providers.map((p) => ({ label: p.provider_name, value: p.name })),
              ],
              onChange: (value) => setFilter('provider', value),
            },
            modalityFilter(filters.modality, modalityOptions, (value) => setFilter('modality', value)),
          ]}
        />
      }
    >
      <ProviderModelTabs />
      {error && !initialLoading && (
        <div className="text-center py-12">
          <p className="text-destructive mb-4">Failed to load models</p>
          <p className="text-sm text-steel mb-4">{error.message || 'An error occurred while fetching models.'}</p>
        </div>
      )}
      <GridView
        items={models}
        columns={{ sm: 1, md: 2, lg: 3 }}
        loading={initialLoading}
        emptyState={
          isFiltered ? (
            <EmptyState
              variant="no-results"
              icon={Cpu}
              title="No models found"
              filterTerm={search}
              secondaryAction={{
                label: 'Clear filters',
                onClick: () => {
                  setSearch('');
                  setFilter('provider', 'all');
                  setFilter('modality', 'all');
                },
              }}
            />
          ) : (
            <EmptyState
              variant="create"
              icon={Cpu}
              title="No models"
              description="Add a model to use with your AI providers."
              action={access.canCreate ? { label: 'Add model', onClick: handleAddModel } : undefined}
            />
          )
        }
        renderItem={(model) => {
          const pricingSummary = formatPricingSummary(model);
          const modalities = parseModalityBadges(model.modalities);
          const decisionOnly = isDecisionOnly(model.modalities);

          return (
            <ItemCard
              key={model.name}
              title={model.model_name}
              description={resolveProviderName(model.provider, providerMap)}
              icon={Cpu}
              metadata={[
                { label: 'Provider', value: resolveProviderName(model.provider, providerMap), icon: undefined },
                ...(pricingSummary ? [{ label: 'Pricing', value: pricingSummary, icon: DollarSign }] : []),
              ]}
              badges={modalities.map((modality) => ({
                label: modality,
                variant: decisionOnly && modality === 'Decision' ? ('success' as const) : ('secondary' as const),
              }))}
              actions={[
                {
                  icon: Settings,
                  label: 'Configure',
                  onClick: () => handleConfigure(model),
                  variant: 'ghost',
                },
                ...decisionDeploymentActions(decisionOnly),
              ]}
              menuActions={access.canDelete ? [
                {
                  icon: Trash2,
                  label: 'Delete',
                  onClick: () => setDeleteTarget(model),
                  variant: 'destructive',
                },
              ] : []}
              onClick={() => handleConfigure(model)}
            />
          );
        }}
        keyExtractor={(model) => model.name}
      />
      <LoadMoreButton
        hasMore={hasMore}
        loading={loadingMore}
        onLoadMore={loadMore}
        disabled={!!search || initialLoading}
      />
      {!hasMore && models.length > 0 && (
        <div className="text-center py-4 text-sm font-body text-steel">
          {total !== undefined ? `Showing all ${total} models` : 'No more models to load'}
        </div>
      )}

      <Dialog open={configureModalOpen} onOpenChange={setConfigureModalOpen}>
        <DialogContent className="sm:max-w-[520px] max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>
              {isEditing ? `Configure ${selectedModel?.model_name || 'Model'}` : 'Add Model'}
            </DialogTitle>
            <DialogDescription>
              {isEditing ? 'Update model configuration settings' : 'Create a new AI model'}
            </DialogDescription>
          </DialogHeader>

          {loadingModel ? (
            <div className="flex items-center justify-center py-8">
              <Loader2 className="h-6 w-6 animate-spin text-steel-soft" />
            </div>
          ) : (
            <div className="space-y-4 py-4">
              <div className="space-y-2">
                <Label htmlFor="model_name">
                  Model Name <span className="text-destructive">*</span>
                </Label>
                <Input
                  id="model_name"
                  type="text"
                  placeholder="Enter model name (e.g., gpt-4, claude-3)"
                  value={formData.model_name}
                  onChange={(e) => setFormData({ ...formData, model_name: e.target.value })}
                  required
                />
              </div>

              <div className="space-y-2">
                <Label htmlFor="provider">
                  Provider <span className="text-destructive">*</span>
                </Label>
                <LinkFieldControl
                  value={formData.provider}
                  linkTo={linkRoutes.aiProvider}
                >
                  <Select
                    value={formData.provider}
                    onValueChange={(value) => setFormData({ ...formData, provider: value })}
                  >
                    <SelectTrigger id="provider">
                      <SelectValue placeholder="Select a provider" />
                    </SelectTrigger>
                    <SelectContent>
                      {providers.map((p) => (
                        <SelectItem key={p.name} value={p.name}>
                          {p.provider_name}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </LinkFieldControl>
              </div>

              <div className="space-y-2">
                <Label htmlFor="modalities">Modality</Label>
                <MultiSelectCombobox
                  options={modalityOptions.map((opt) => ({ value: opt, label: opt }))}
                  values={formData.modalities}
                  onValuesChange={(values) => setFormData({ ...formData, modalities: values })}
                  placeholder="Select modalities"
                  searchPlaceholder="Search modalities..."
                />
                <p className="text-xs text-steel-soft">
                  Select one or more supported modalities / tasks for this model. Used to filter model pickers (e.g. image generation, TTS, transcription).
                </p>
              </div>

              <div className="border-t pt-4 space-y-4">
                {isEditing && selectedModel && (
                  <EffectivePricePanel modelName={selectedModel.name} />
                )}
                <div className="space-y-2">
                  <Label id="price_source_label">Price source</Label>
                  <RadioGroup
                    aria-labelledby="price_source_label"
                    value={formData.price_source}
                    onValueChange={(value) => setFormData({ ...formData, price_source: value as PriceSource })}
                  >
                    {priceSourceOptions.map((option) => (
                      <div key={option.value} className="flex items-start gap-3">
                        <RadioGroupItem value={option.value} id={`price_source_${option.id}`} className="mt-0.5" />
                        <div className="space-y-0.5">
                          <Label htmlFor={`price_source_${option.id}`}>{option.label}</Label>
                          <p className="text-xs text-steel-soft">{option.description}</p>
                        </div>
                      </div>
                    ))}
                  </RadioGroup>
                </div>

                {formData.price_source === 'Custom' && (
                  <div className="space-y-3">
                    <div className="space-y-2">
                      <Label htmlFor="input_cost">Input cost per 1M tokens (USD)</Label>
                      <p className="text-xs text-steel-soft">
                        Cost in USD per 1 million prompt/input tokens. E.g. enter 2.50 for $2.50 per 1M tokens. Enter 0 for free/self-hosted models.
                      </p>
                      <Input
                        id="input_cost"
                        type="number"
                        min="0"
                        step="0.00000001"
                        placeholder="e.g. 2.50"
                        value={formData.input_cost_per_1m_tokens}
                        onChange={(e) =>
                          setFormData({ ...formData, input_cost_per_1m_tokens: e.target.value })
                        }
                      />
                    </div>
                    <div className="space-y-2">
                      <Label htmlFor="output_cost">Output cost per 1M tokens (USD)</Label>
                      <p className="text-xs text-steel-soft">
                        Cost in USD per 1 million completion/output tokens. E.g. enter 10.00 for $10.00 per 1M tokens.
                      </p>
                      <Input
                        id="output_cost"
                        type="number"
                        min="0"
                        step="0.00000001"
                        placeholder="e.g. 10.00"
                        value={formData.output_cost_per_1m_tokens}
                        onChange={(e) =>
                          setFormData({ ...formData, output_cost_per_1m_tokens: e.target.value })
                        }
                      />
                    </div>
                    <div className="space-y-2">
                      <Label htmlFor="cached_input_cost">Cache read cost per 1M tokens (USD)</Label>
                      <p className="text-xs text-steel-soft">
                        Price for prompt cache hits. Leave blank to bill cached tokens at the input rate.
                      </p>
                      <Input
                        id="cached_input_cost"
                        type="number"
                        min="0"
                        step="0.00000001"
                        placeholder="Blank = input rate"
                        value={formData.cached_input_cost_per_1m_tokens}
                        onChange={(e) =>
                          setFormData({ ...formData, cached_input_cost_per_1m_tokens: e.target.value })
                        }
                      />
                    </div>
                    <div className="space-y-2">
                      <Label htmlFor="cached_input_write_cost">Cache write cost per 1M tokens (USD)</Label>
                      <p className="text-xs text-steel-soft">
                        Price for tokens written to the prompt cache (for example Anthropic cache creation). Leave blank to bill them at the input rate.
                      </p>
                      <Input
                        id="cached_input_write_cost"
                        type="number"
                        min="0"
                        step="0.00000001"
                        placeholder="Blank = input rate"
                        value={formData.cached_input_write_cost_per_1m_tokens}
                        onChange={(e) =>
                          setFormData({ ...formData, cached_input_write_cost_per_1m_tokens: e.target.value })
                        }
                      />
                    </div>
                  </div>
                )}
              </div>

              <div className="border-t pt-4 space-y-4">
                <div>
                  <Label>Chat Capability Overrides</Label>
                  <p className="text-xs text-steel-soft mt-0.5">
                    Force these chat capabilities off for every agent using this model, regardless of each agent&apos;s own setting — useful for small/local models where the extra prompt instructions or tools would waste context.
                  </p>
                </div>
                <div className="flex items-center justify-between">
                  <div className="space-y-0.5">
                    <Label htmlFor="disable_ask_user">Disable Ask User</Label>
                    <p className="text-xs text-steel-soft">
                      Force off the ask_user structured-question tool for agents using this model.
                    </p>
                  </div>
                  <Switch
                    id="disable_ask_user"
                    checked={formData.disable_ask_user}
                    onCheckedChange={(checked) =>
                      setFormData({ ...formData, disable_ask_user: checked })
                    }
                  />
                </div>
                <div className="flex items-center justify-between">
                  <div className="space-y-0.5">
                    <Label htmlFor="disable_rich_elements">Disable Rich Elements</Label>
                    <p className="text-xs text-steel-soft">
                      Force off chart/HTML/SVG/mermaid/media rich-element instructions for agents using this model.
                    </p>
                  </div>
                  <Switch
                    id="disable_rich_elements"
                    checked={formData.disable_rich_elements}
                    onCheckedChange={(checked) =>
                      setFormData({ ...formData, disable_rich_elements: checked })
                    }
                  />
                </div>
                <div className="flex items-center justify-between">
                  <div className="space-y-0.5">
                    <Label htmlFor="disable_document_artifacts">Disable Document Artifacts</Label>
                    <p className="text-xs text-steel-soft">
                      Force off document-artifact authoring/export/redline for agents using this model.
                    </p>
                  </div>
                  <Switch
                    id="disable_document_artifacts"
                    checked={formData.disable_document_artifacts}
                    onCheckedChange={(checked) =>
                      setFormData({ ...formData, disable_document_artifacts: checked })
                    }
                  />
                </div>
              </div>
            </div>
          )}

          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setConfigureModalOpen(false)}
              disabled={saving || loadingModel}
            >
              Cancel
            </Button>
            <Button
              onClick={handleSave}
              disabled={saving || loadingModel}
            >
              {saving ? (
                <>
                  <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                  {isEditing ? 'Saving...' : 'Creating...'}
                </>
              ) : (
                isEditing ? 'Save' : 'Create'
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <AlertDialog open={!!deleteTarget} onOpenChange={(open) => { if (!deleting && !open) setDeleteTarget(null); }}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete "{deleteTarget?.model_name}"?</AlertDialogTitle>
            <AlertDialogDescription>
              This will permanently delete the model. Agents using this model will need to be
              reconfigured with a different one. This action cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deleting}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={handleConfirmDelete}
              disabled={deleting}
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
            >
              {deleting ? 'Deleting...' : 'Delete'}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </PageFrame>
  );
}
