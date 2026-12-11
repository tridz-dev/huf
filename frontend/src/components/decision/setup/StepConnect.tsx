import { Field } from '@/components/ui/field';
import { Label } from '@/components/ui/label';
import { Input } from '@/components/ui/input';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import type { TransportInfo } from '@/types/decision.types';
import type { SetupEntry } from '@/services/decision/decisionSetupApi';
import { usesKey, type DraftErrors, type WizardDraft } from './setupState';

interface StepConnectProps {
  draft: WizardDraft;
  entry: SetupEntry | null;
  transports: TransportInfo[];
  errors: DraftErrors;
  showErrors: boolean;
  onChange: (patch: Partial<WizardDraft>) => void;
}

const NEW_KEY = '__new__';

/** Step 2: who serves the model and how Huf reaches it. */
export function StepConnect({ draft, entry, transports, errors, showErrors, onChange }: StepConnectProps) {
  const err = (key: keyof WizardDraft) => (showErrors ? errors[key] : undefined);

  if (draft.local) {
    return (
      <div className="space-y-4">
        <Field label="Name" required error={err('label')} hint="Shown wherever you pick a model.">
          <Input value={draft.label} onChange={(e) => onChange({ label: e.target.value })} />
        </Field>
        <p className="text-ui-text text-steel">
          This decision method runs inside Huf, so there is no provider, key or web address to set up.
        </p>
      </div>
    );
  }

  const providers = entry?.providers ?? [];
  const available = transports.filter((t) => t.available);
  const unavailable = transports.filter((t) => !t.available);

  return (
    <div className="space-y-4">
      <Field label="Name" required error={err('label')} hint="Shown wherever you pick a model.">
        <Input value={draft.label} onChange={(e) => onChange({ label: e.target.value })} />
      </Field>

      <Field label="Model id" required error={err('modelId')} hint="The id the provider uses for this model, for example clef-flash.">
        <Input className="font-mono" value={draft.modelId} onChange={(e) => onChange({ modelId: e.target.value })} />
      </Field>

      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          label="Wire protocol"
          required
          error={err('wireProtocol')}
          hint="How requests are sent. Pick the one the provider documents."
        >
          {(props) => (
            <Select value={draft.wireProtocol} onValueChange={(v) => {
              const next = transports.find((x) => x.id === v);
              const previous = transports.find((x) => x.id === draft.wireProtocol);
              // Follow the protocol's own path unless the person typed a custom one: a path left
              // over from the previous protocol (for example /v1/systemone) would be wrong here.
              const keep = draft.endpointPath && draft.endpointPath !== previous?.default_endpoint_path;
              onChange({ wireProtocol: v, endpointPath: keep ? draft.endpointPath : next?.default_endpoint_path || '' });
            }}>
              <SelectTrigger {...props}>
                <SelectValue placeholder="Choose a protocol" />
              </SelectTrigger>
              <SelectContent>
                {available.map((t) => (
                  <SelectItem key={t.id} value={t.id}>{t.label}</SelectItem>
                ))}
                {unavailable.map((t) => (
                  <SelectItem key={t.id} value={t.id} disabled>{t.label} (not available)</SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
        </Field>

        <Field label="Endpoint path" error={err('endpointPath')} hint="Added to the web address, for example /v1/decisions.">
          <Input className="font-mono" value={draft.endpointPath} onChange={(e) => onChange({ endpointPath: e.target.value })} />
        </Field>
      </div>

      <Field
        label="Web address"
        required={draft.needsBaseUrl}
        error={err('baseUrl')}
        hint={draft.needsBaseUrl ? 'The provider base URL, for example https://api.example.com.' : 'Leave as is unless you use a proxy.'}
      >
        <Input className="font-mono" inputMode="url" value={draft.baseUrl} onChange={(e) => onChange({ baseUrl: e.target.value })} />
      </Field>

      {draft.auth === 'optional' && (
        <fieldset className="space-y-2" aria-describedby={err('authChoice') ? 'auth-choice-error' : undefined}>
          <legend className="text-ui-text text-ink">Sign-in</legend>
          <RadioGroup
            value={draft.authChoice}
            onValueChange={(v) => onChange({ authChoice: v as WizardDraft['authChoice'], ...(v === 'none' ? { apiKey: '' } : {}) })}
            aria-label="Sign-in"
          >
            <div className="flex items-center gap-2">
              <RadioGroupItem id="auth-key" value="key" />
              <Label htmlFor="auth-key" className="text-ui-text text-ink">Use an API key</Label>
            </div>
            <div className="flex items-center gap-2">
              <RadioGroupItem id="auth-none" value="none" />
              <Label htmlFor="auth-none" className="text-ui-text text-ink">No key needed (self-hosted)</Label>
            </div>
          </RadioGroup>
          {err('authChoice') && <p id="auth-choice-error" role="alert" className="text-micro text-destructive">{err('authChoice')}</p>}
        </fieldset>
      )}

      {draft.auth === 'optional' && draft.authChoice === 'none' && (
        <p className="text-ui-text text-steel">
          Huf will not send a key to this endpoint. Choose this only for a local or self-hosted endpoint that does not check one.
        </p>
      )}

      {usesKey(draft) && (
        <div className="grid gap-4 sm:grid-cols-2">
          {providers.length > 0 && (
            <Field label="Provider" hint="Reuse a provider you already set up, or add a new key.">
              {(props) => (
                <Select value={draft.provider || NEW_KEY} onValueChange={(v) => onChange({ provider: v === NEW_KEY ? '' : v })}>
                  <SelectTrigger {...props}><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {providers.map((p) => (<SelectItem key={p} value={p}>{p}</SelectItem>))}
                    <SelectItem value={NEW_KEY}>Add a new key</SelectItem>
                  </SelectContent>
                </Select>
              )}
            </Field>
          )}
          <Field
            label="API key"
            required={!draft.provider}
            error={err('apiKey')}
            hint="Stored encrypted on the provider. It is never shown again."
          >
            <Input
              type="password"
              autoComplete="off"
              placeholder={draft.provider ? 'Leave empty to keep the saved key' : ''}
              value={draft.apiKey}
              onChange={(e) => onChange({ apiKey: e.target.value })}
            />
          </Field>
        </div>
      )}
    </div>
  );
}
