import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Cpu, Settings, Loader2, Plus, Zap, Star, Power } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { healthOf, type DeploymentRow } from '@/components/decision/policy/deploymentRow';
import { ModelsTab } from '@/components/decision/policy/ModelsTab';
import { useDecisionCapabilities } from '@/components/decision/capabilities/useDecisionCapabilities';
import { DecisionRuntimeSettingsCard } from '@/components/decision/DecisionRuntimeSettingsCard';
import { RuntimeDisabledBanner } from '@/components/decision/RuntimeDisabledBanner';
import { PageFrame } from '@/layouts/PageFrame';
import { ProviderModelTabs } from '@/components/settings/ProviderModelTabs';
import { FilterBar, GridView, EmptyState, ItemCard } from '@/components/dashboard';
import {
  DeploymentFields,
  deploymentDocToForm,
  emptyDeploymentFormData,
  getDeploymentDoc,
  deploymentFormToPayload,
  validateDeploymentForm,
  type DeploymentFormData,
} from '@/components/decision/DeploymentForm';
import {
  listDecisionModels,
  type DecisionModel,
  testDeployment,
  saveDecisionDeployment, setDefaultDeployment,
  saveDecisionModel,
  getSetupCatalog, setupDeployment,
  type SetupCatalogEntry,
} from '@/services/decision/decisionApi';
import { getProviders } from '@/services/providerApi';
import type { AIProvider } from '@/types/agent.types';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { ProbeFailureDetails } from '@/components/decision/policy/ProbeFailureDetails';
import { deploymentLabels, describeProbeFailure, effectiveDefaultNames } from '@/components/decision/policy/deploymentPickers';
import { AddDeploymentDialog } from '@/components/decision/AddDeploymentDialog';
import { useSaveShortcut } from '@/hooks/useSaveShortcut';

export function DecisionModelsPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const { canAdmin } = useDecisionCapabilities();
  const [tab, setTab] = useState('deployments');
  const [models, setModels] = useState<DecisionModel[]>([]);
  const [rows, setRows] = useState<DeploymentRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [providerFilter, setProviderFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');
  const [busy, setBusy] = useState<string | null>(null);

  // Configure dialog (edit an existing deployment)
  const [configureTarget, setConfigureTarget] = useState<DeploymentRow | null>(null);
  const [loadingDoc, setLoadingDoc] = useState(false);
  const [saving, setSaving] = useState(false);
  const [formData, setFormData] = useState<DeploymentFormData>(emptyDeploymentFormData);

  // Add dialog (replaces the old System One wizard)
  const [addOpen, setAddOpen] = useState(false);
  const [catalog, setCatalog] = useState<SetupCatalogEntry[]>([]);
  const [providers, setProviders] = useState<AIProvider[]>([]);
  const [adding, setAdding] = useState(false);

  const loadRows = async () => {
    setLoading(true);
    try {
      const loaded = await listDecisionModels();
      setModels(loaded);
      setRows(
        loaded.flatMap((m) =>
          (m.deployments || []).map((d) => ({
            ...d,
            decision_model_name: m.display_name || m.model_name,
            decision_model: m.name,
          })),
        ),
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadRows();
    getProviders()
      .then((data) => setProviders(Array.isArray(data) ? data : data.items))
      .catch((e) => console.error('Error fetching providers:', e));
  }, []);

  // `?setup=1` (older deep link to the wizard) now opens the Add dialog.
  useEffect(() => {
    if (searchParams.get('setup') === '1') {
      openAdd();
      setSearchParams({}, { replace: true });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const labels = useMemo(() => deploymentLabels(rows), [rows]);
  const defaultNames = useMemo(() => effectiveDefaultNames(rows), [rows]);

  const providerOptions = useMemo(
    () => Array.from(new Set(rows.map((r) => r.provider).filter(Boolean))).sort(),
    [rows],
  );

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return rows.filter((r) => {
      if (providerFilter !== 'all' && r.provider !== providerFilter) return false;
      if (statusFilter === 'enabled' && !r.enabled) return false;
      if (statusFilter === 'disabled' && r.enabled) return false;
      if (statusFilter === 'unhealthy' && healthOf(r) !== 'unhealthy') return false;
      if (!q) return true;
      return [r.deployment_name, r.provider, r.provider_model_id, r.decision_model_name, r.name]
        .filter(Boolean)
        .some((v) => String(v).toLowerCase().includes(q));
    });
  }, [rows, search, providerFilter, statusFilter]);

  // ---- row actions -------------------------------------------------------

  const handleTest = async (d: DeploymentRow) => {
    setBusy(d.name);
    try {
      const result = await testDeployment(d.name);
      if (result.status === 'success') {
        toast.success(`Connection successful (${result.latency_ms}ms)`);
      } else {
        toast.error(describeProbeFailure(result.error_code).title, { description: <ProbeFailureDetails code={result.error_code} /> });
      }
      await loadRows();
    } catch {
      // testDeployment already surfaced the error
    } finally {
      setBusy(null);
    }
  };

  const setModelEnabled = async (m: DecisionModel, enabled: boolean) => {
    setBusy(m.name);
    try {
      await saveDecisionModel(m.name, { enabled: enabled ? 1 : 0 });
      toast.success(enabled ? 'Model enabled' : 'Model disabled');
      await loadRows();
    } catch (e) {
      toast.error('Failed to update model', { description: getFrappeErrorMessage(e) });
    } finally {
      setBusy(null);
    }
  };

  const setField = async (d: DeploymentRow, f: Record<string, unknown>, ok: string, save = () => saveDecisionDeployment(d.name, f)) => {
    setBusy(d.name);
    try {
      await save();
      toast.success(ok);
      await loadRows();
    } catch (e) {
      toast.error('Failed to update deployment', { description: getFrappeErrorMessage(e) });
    } finally {
      setBusy(null);
    }
  };

  // ---- configure dialog --------------------------------------------------

  const handleConfigure = async (d: DeploymentRow) => {
    setConfigureTarget(d);
    setLoadingDoc(true);
    try {
      setFormData(deploymentDocToForm(await getDeploymentDoc(d.name)));
    } catch (e) {
      toast.error('Failed to load deployment details');
      console.error(e);
    } finally {
      setLoadingDoc(false);
    }
  };

  const handleSave = async () => {
    if (!configureTarget) return;
    const invalid = validateDeploymentForm(formData);
    if (invalid) {
      toast.error(invalid);
      return;
    }
    setSaving(true);
    try {
      await saveDecisionDeployment(configureTarget.name, deploymentFormToPayload(formData));
      toast.success('Deployment updated');
      setConfigureTarget(null);
      await loadRows();
    } catch (e) {
      toast.error('Failed to update deployment', { description: getFrappeErrorMessage(e) });
    } finally {
      setSaving(false);
    }
  };

  useSaveShortcut({
    onSave: handleSave,
    enabled: !!configureTarget && !loadingDoc,
    isSubmitting: saving,
    allowInDialog: true,
  });

  // ---- add dialog --------------------------------------------------------

  function openAdd() {
    setAddOpen(true);
    getSetupCatalog().then(setCatalog);
  }

  const handleAdd = async (entry: SetupCatalogEntry, provider: string) => {
    if (!provider) {
      toast.error('Choose a model and a provider');
      return;
    }
    setAdding(true);
    try {
      const result = await setupDeployment(provider, entry.model_name);
      if (result.probe.status === 'success') {
        toast.success(`Deployment added and enabled (${result.probe.latency_ms}ms)`);
      } else {
        toast.warning('Deployment added but left disabled: the connection test failed.', { description: <ProbeFailureDetails code={result.probe.error_code} /> });
      }
      setAddOpen(false);
      await loadRows();
    } catch {
      // setupDeployment already surfaced the error
    } finally {
      setAdding(false);
    }
  };

  const goToProviders = (entry: SetupCatalogEntry | null, provider: string) => {
    setAddOpen(false);
    if (provider) {
      navigate(`/providers?configure=${encodeURIComponent(provider)}`);
    } else if (entry?.provider_brand === 'openrouter') {
      navigate('/providers?starter=openrouter');
    } else {
      navigate('/providers');
    }
  };

  const isFiltered = !!search || providerFilter !== 'all' || statusFilter !== 'all';

  return (
    <PageFrame
      title="Decision models"
      actions={
        <Button variant="display" size="sm" onClick={openAdd}>
          <Plus className="w-4 h-4 mr-2" />
          Add deployment
        </Button>
      }
      filters={
        <FilterBar
          searchPlaceholder="Search deployments..."
          searchValue={search}
          onSearchChange={setSearch}
          filters={[
            {
              label: 'Provider',
              value: providerFilter,
              options: [
                { label: 'All providers', value: 'all' },
                ...providerOptions.map((p) => ({ label: p, value: p })),
              ],
              onChange: setProviderFilter,
            },
            {
              label: 'Status',
              value: statusFilter,
              options: [
                { label: 'All statuses', value: 'all' },
                { label: 'Enabled', value: 'enabled' },
                { label: 'Disabled', value: 'disabled' },
                { label: 'Unhealthy', value: 'unhealthy' },
              ],
              onChange: setStatusFilter,
            },
          ]}
        />
      }
    >
      <RuntimeDisabledBanner />
      <ProviderModelTabs />
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="models">Models</TabsTrigger>
          <TabsTrigger value="deployments">Deployments</TabsTrigger>
          <TabsTrigger value="settings">Settings</TabsTrigger>
        </TabsList>
        <TabsContent value="models" className="mt-4">
          <ModelsTab models={models} loading={loading} canAdmin={canAdmin} busy={busy} onToggle={setModelEnabled} onAdd={openAdd} />
        </TabsContent>
        <TabsContent value="settings" className="mt-4">
          <DecisionRuntimeSettingsCard />
        </TabsContent>
        <TabsContent value="deployments" className="mt-4">
      <GridView
        items={filtered}
        columns={{ sm: 1, md: 2, lg: 3 }}
        loading={loading}
        emptyState={
          isFiltered ? (
            <EmptyState
              variant="no-results"
              icon={Cpu}
              title="No deployments found"
              filterTerm={search}
              secondaryAction={{
                label: 'Clear filters',
                onClick: () => {
                  setSearch('');
                  setProviderFilter('all');
                  setStatusFilter('all');
                },
              }}
            />
          ) : (
            <EmptyState
              variant="create"
              icon={Cpu}
              title="No decision deployments"
              description="Decision models answer bounded questions (pick one, yes/no, score) fast and cheaply. Add a deployment to connect one through a provider."
              action={{ label: 'Add deployment', onClick: openAdd }}
              secondaryAction={{
                label: 'Use a local rules/classifier backend',
                onClick: () => navigate('/decisions/new'),
              }}
            />
          )
        }
        keyExtractor={(d) => d.name}
        renderItem={(d) => {
          const health = healthOf(d);
          return (
            <ItemCard
              key={d.name}
              title={labels[d.name] || d.deployment_name || d.name}
              description={d.decision_model_name}
              icon={Cpu}
              status={{
                label: d.enabled ? 'Enabled' : 'Disabled',
                variant: d.enabled ? 'success' : 'secondary',
              }}
              metadata={[
                { label: 'Provider', value: d.provider || '-' },
                { label: 'Model', value: d.provider_model_id || '-' },
                { label: 'Priority', value: String(d.priority ?? 0) },
                ...(d.latency_budget_ms
                  ? [{ label: 'Latency budget', value: `${d.latency_budget_ms}ms` }]
                  : []),
              ]}
              badges={[
                ...(defaultNames.has(d.name) ? [{ label: 'Default', variant: 'default' as const }] : []),
                { label: d.wire_protocol, variant: 'secondary' as const },
                ...(health !== 'unknown'
                  ? [{
                      label: health === 'healthy' ? 'Healthy' : 'Unhealthy',
                      variant: health === 'healthy' ? ('success' as const) : ('destructive' as const),
                    }]
                  : []),
              ]}
              actions={[
                { icon: Settings, label: 'Configure', onClick: () => handleConfigure(d), variant: 'ghost' },
                {
                  icon: Zap,
                  label: 'Test connection',
                  onClick: () => handleTest(d),
                  variant: 'ghost',
                },
              ]}
              menuActions={[
                {
                  icon: Power,
                  label: d.enabled ? 'Disable' : 'Enable',
                  onClick: () =>
                    setField(d, { enabled: d.enabled ? 0 : 1 }, d.enabled ? 'Deployment disabled' : 'Deployment enabled'),
                },
                ...(!d.is_default_for_model
                  ? [{
                      icon: Star,
                      label: 'Make default',
                      onClick: () => setField(d, {}, 'Default deployment updated', () => setDefaultDeployment(d.name)),
                    }]
                  : []),
              ]}
              onClick={() => handleConfigure(d)}
            />
          );
        }}
      />
      {!loading && filtered.length > 0 && (
        <div className="text-center py-4 text-sm font-body text-steel">
          Showing {filtered.length} of {rows.length} deployments
        </div>
      )}
        </TabsContent>
      </Tabs>

      {/* Configure an existing deployment */}
      <Dialog open={!!configureTarget} onOpenChange={(open) => !open && !saving && setConfigureTarget(null)}>
        <DialogContent className="sm:max-w-[520px] max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Configure {configureTarget?.deployment_name || 'Deployment'}</DialogTitle>
            <DialogDescription>
              {configureTarget
                ? `${configureTarget.decision_model_name} via ${configureTarget.provider} · ${configureTarget.provider_model_id}`
                : 'Update deployment settings'}
            </DialogDescription>
          </DialogHeader>

          {loadingDoc ? (
            <div className="flex items-center justify-center py-8">
              <Loader2 className="h-6 w-6 animate-spin text-steel-soft" />
            </div>
          ) : (
            <>
              {configureTarget && (
                <div className="flex items-center justify-between rounded-lg border border-line px-3 py-2 text-sm mt-2">
                  <div>
                    <p className="text-ink">
                      Health:{' '}
                      {healthOf(configureTarget) === 'unknown'
                        ? 'not checked yet'
                        : healthOf(configureTarget)}
                    </p>
                    {configureTarget.last_healthcheck && (
                      <p className="text-xs text-steel-soft">Last checked {configureTarget.last_healthcheck}</p>
                    )}
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={busy === configureTarget.name}
                    onClick={async () => {
                      await handleTest(configureTarget);
                      setConfigureTarget(null);
                    }}
                  >
                    {busy === configureTarget.name ? (
                      <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                    ) : (
                      <Zap className="h-4 w-4 mr-2" />
                    )}
                    Test connection
                  </Button>
                </div>
              )}
              <DeploymentFields value={formData} onChange={setFormData} />
            </>
          )}

          <DialogFooter>
            <Button variant="outline" onClick={() => setConfigureTarget(null)} disabled={saving || loadingDoc}>
              Cancel
            </Button>
            <Button onClick={handleSave} disabled={saving || loadingDoc}>
              {saving ? (
                <>
                  <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                  Saving...
                </>
              ) : (
                'Save'
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Add a new deployment from the catalog */}
      <AddDeploymentDialog
        open={addOpen}
        onOpenChange={setAddOpen}
        adding={adding}
        catalog={catalog}
        providers={providers}
        onAdd={handleAdd}
        onManageProviders={goToProviders}
      />
    </PageFrame>
  );
}
