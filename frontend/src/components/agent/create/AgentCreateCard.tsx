/**
 * AgentCreateCard: the "New agent" one-card flow (OneCardCreate + Fields +
 * TemplateChips + model line). No routing: the parent decides what happens
 * after `onCreate`.
 */
import { useEffect, useRef, useState } from 'react';
import { OneCardCreate, ErrorSummary, focusFirstError, TemplateChips, TemplateGallery, type FormError } from '@/components/builder';
import { Button } from '@/components/ui/button';
import { Field } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Combobox } from '@/components/ui/combobox';
import { Badge } from '@/components/ui/badge';
import { Check } from 'lucide-react';
import type { AIModel } from '@/types/agent.types';
import { ProviderLogo, brandForModel } from '@/components/hufInference/ProviderLogos';
import { HUF_INFERENCE, useConfiguredProviders, useModelSource } from '@/components/hufInference/modelSource';
import { useHufWallet } from '@/components/hufInference/walletStore';
import { WALLET_COPY, bareModelId } from '@/components/hufInference/walletCopy';
import { WalletPromoCard } from '@/components/hufInference/WalletPromoCard';
import { ProviderModelDialogs } from '@/components/agent/form/ProviderModelDialogs';
import { AGENT_EXAMPLES, type AgentExample } from './agentExamples';
import { getWorkspaceDefaultModel } from '@/services/agentForm/agentFormApi';
import { getModels, getProviders } from '@/services/providerApi';

export interface AgentCreateValues {
  agent_name: string;
  instructions: string;
  provider?: string;
  model?: string;
}

/** Featured examples shown as chips; the full set lives in the gallery. */
export const AGENT_TEMPLATES = AGENT_EXAMPLES.filter((e) => e.featured);
const toChip = (e: AgentExample) => ({ id: e.id, label: e.label, description: e.description, meta: e.sets, category: e.category });

interface Props {
  onCreate: (values: AgentCreateValues) => void | Promise<void>;
  busy?: boolean;
  onCancel?: () => void;
  /** Shown above the form, e.g. a server error from the last attempt. */
  error?: string;
}

export function AgentCreateCard({ onCreate, busy, onCancel, error }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [name, setName] = useState('');
  const [instructions, setInstructions] = useState('');
  const [template, setTemplate] = useState<string>();
  const [errs, setErrs] = useState<FormError[]>([]);
  const [model, setModel] = useState<{ provider: string | null; model: string | null }>({ provider: null, model: null });
  const [modelState, setModelState] = useState<'loading' | 'ready' | 'none' | 'unavailable'>('loading');
  const [gallery, setGallery] = useState(false);
  const [changing, setChanging] = useState(false);
  const [providers, setProviders] = useState<{ name: string; provider_name: string }[]>([]);
  const [allModels, setAllModels] = useState<AIModel[]>([]);
  const configured = useConfiguredProviders();
  const wallet = useHufWallet();
  const [dialog, setDialog] = useState<'provider' | 'model' | null>(null);

  useEffect(() => {
    let live = true;
    getWorkspaceDefaultModel()
      .then((d) => { if (!live) return; setModel(d); setModelState(d.model ? 'ready' : 'none'); })
      .catch(() => { if (live) setModelState('unavailable'); });
    return () => { live = false; };
  }, []);

  const refreshDefaultModel = async () => {
    try {
      const d = await getWorkspaceDefaultModel();
      setModel(d);
      setModelState(d.model ? 'ready' : 'none');
    } catch { setModelState('unavailable'); }
  };

  const startChange = async () => {
    setChanging(true);
    try {
      setProviders((await getProviders()) as { name: string; provider_name: string }[]);
      const all = (await getModels()) as unknown as AIModel[];
      setAllModels(Array.isArray(all) ? all : []);
    } catch { /* selects stay empty */ }
  };

  const reloadProviders = async () => { try { setProviders((await getProviders()) as never[]); } catch { /* ignore */ } };
  const loadModels = async () => { try { setAllModels((await getModels()) as unknown as AIModel[]); } catch { /* ignore */ } };
  const { sourceOptions, sourceValue, resolveSource, modelOptions } = useModelSource({
    providers, models: allModels, configured, provider: model.provider ?? '', model: model.model ?? '',
    balanceUsd: wallet.status === 'connected' ? wallet.balanceUsd : null,
    onAddModel: model.provider ? () => setDialog('model') : undefined,
  });
  const modelBrand = model.model ? brandForModel(model.model) : undefined;

  const pick = (id: string) => {
    const t = AGENT_EXAMPLES.find((x) => x.id === id);
    if (!t) return;
    setTemplate(id);
    setInstructions(t.instructions);
    if (!name.trim()) setName(t.label);
  };

  // A non-featured pick from the gallery joins the chips so the choice stays visible.
  const picked = AGENT_EXAMPLES.find((e) => e.id === template && !e.featured);
  const chips = picked ? [...AGENT_TEMPLATES, picked] : AGENT_TEMPLATES;

  const submit = () => {
    const found: FormError[] = [];
    if (!name.trim()) found.push({ fieldId: 'agent-name', message: 'Give your agent a name' });
    if (!instructions.trim()) found.push({ fieldId: 'agent-instructions', message: 'Add instructions so it knows what to do' });
    setErrs(found);
    if (found.length) { requestAnimationFrame(() => focusFirstError(ref.current)); return; }
    void onCreate({
      agent_name: name.trim(), instructions: instructions.trim(),
      provider: model.provider ?? undefined, model: model.model ?? undefined,
    });
  };
  const dupName = !!error && /already|duplicate|exists|used/i.test(error);
  const errFor = (id: string) => errs.find((e) => e.fieldId === id)?.message
    ?? (id === 'agent-name' && dupName ? 'This name is already used. Choose a different name.' : undefined);

  return (
    <div ref={ref}>
      <OneCardCreate title="New agent" description="Describe what it should do. You can change everything later."
        submitLabel="Create and try it" onSubmit={submit} busy={busy} disabled={(modelState === 'none' || modelState === 'ready') && !model.model}
        secondary={onCancel && <Button type="button" variant="ghost" onClick={onCancel}>Cancel</Button>}>
        <ErrorSummary errors={errs} />
        {error && !dupName && <p role="alert" className="text-micro text-destructive">{error}</p>}
        <Field label="Name" required id="agent-name" error={errFor('agent-name')}>
          <Input id="agent-name" aria-invalid={errFor('agent-name') ? true : undefined} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Support assistant" autoComplete="off" autoFocus />
        </Field>
        <Field label="Instructions" required id="agent-instructions" error={errFor('agent-instructions')}
          hint="Say who it helps, what it can look up or change, and when to hand off to a person.">
          <Textarea id="agent-instructions" aria-describedby="agent-instructions-note" aria-invalid={errFor('agent-instructions') ? true : undefined} rows={6} value={instructions} onChange={(e) => setInstructions(e.target.value)}
            placeholder="Describe what this agent should do — e.g. answer order questions from our Orders table and escalate refunds over $200 to a person." />
        </Field>
        <TemplateChips lead="Or start from an example:" label="Example agents" items={chips.map(toChip)}
          onPick={pick} activeId={template} onMore={() => setGallery(true)} />
        <TemplateGallery open={gallery} onOpenChange={setGallery} items={AGENT_EXAMPLES.map(toChip)} onPick={pick}
          activeId={template} title="Example agents" description="Each one fills in a name and instructions. Edit them, then connect knowledge, tables and channels after you create it." />
        {modelState === 'none' && (
          <WalletPromoCard variant="inline" onComplete={() => void refreshDefaultModel()} />
        )}
        {modelState !== 'none' && !changing && (
          <div className="space-y-1.5">
            <p className="text-ui-text font-medium text-ink">Model <span aria-hidden className="text-destructive">*</span></p>
            <div data-testid="model-line" className="flex min-w-0 items-center gap-3 rounded-md border border-signal/60 bg-panel px-3 py-2">
              {modelBrand ? <ProviderLogo brand={modelBrand} size={20} decorative className="shrink-0 text-ink" /> : null}
              <div className="min-w-0 flex-1">
                <p className="truncate text-ui-text font-semibold text-ink">
                  {modelState === 'loading' ? 'Checking…' : model.model ? bareModelId(model.model) : 'Workspace default'}
                </p>
                {modelState === 'ready' && (
                  <p className="truncate text-micro text-steel">
                    {model.provider === HUF_INFERENCE ? WALLET_COPY.via_wallet : `via ${model.provider} · default`}
                  </p>
                )}
              </div>
              {modelState === 'ready' && <Badge variant="pill-success" className="shrink-0 gap-1"><Check className="h-3 w-3" aria-hidden />{WALLET_COPY.model_ready}</Badge>}
            </div>
            <div className="flex justify-end">
              <Button type="button" variant="link" size="sm" className="h-auto p-0" onClick={() => void startChange()}>{WALLET_COPY.change_model}</Button>
            </div>
          </div>
        )}
        {modelState === 'none' && <p className="text-micro text-steel">{WALLET_COPY.choose_model_hint}</p>}
        {changing && (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={WALLET_COPY.model_source} id="agent-provider">
              <Combobox id="agent-provider" options={sourceOptions} value={sourceValue}
                placeholder="Choose a model source" searchPlaceholder={WALLET_COPY.picker_search_models}
                onValueChange={(v) => { const r = resolveSource(v); if (r) setModel(r.model ? r : { provider: r.provider, model: null }); }}
                footer={<div className="flex items-center justify-between gap-2"><span className="text-muted-foreground">{WALLET_COPY.picker_add_key_prompt}</span><Button type="button" variant="link" size="sm" onClick={() => setDialog('provider')}>{WALLET_COPY.picker_add_key}</Button></div>} />
            </Field>
            <Field label={WALLET_COPY.model} id="agent-model">
              <Combobox id="agent-model" value={model.model ?? ''} placeholder="Choose a model" searchPlaceholder="Search models..."
                options={modelOptions}
                onValueChange={(v) => { if (v) setModel((m) => ({ ...m, model: v })); }} />
            </Field>
          </div>
        )}
      </OneCardCreate>
      <ProviderModelDialogs mode={dialog} onClose={() => setDialog(null)} provider={model.provider ?? ''}
        onProviderCreated={async (n) => { await reloadProviders(); setModel({ provider: n, model: null }); await loadModels(); }}
        onModelCreated={async (n) => { await loadModels(); setModel((m) => ({ ...m, model: n })); }} />
    </div>
  );
}
