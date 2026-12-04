import { Checkbox } from '@/components/ui/checkbox';
import { Field } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import type { SetupBackend } from '@/services/decision/decisionSetupApi';
import { CAPABILITY_FLAGS, type DraftErrors, type WizardDraft } from './setupState';

interface StepAbilitiesProps {
  draft: WizardDraft;
  backends: SetupBackend[];
  errors: DraftErrors;
  showErrors: boolean;
  onChange: (patch: Partial<WizardDraft>) => void;
}

/** Step 3: which decision method computes answers, the model family, and what the model can answer. */
export function StepAbilities({ draft, backends, errors, showErrors, onChange }: StepAbilitiesProps) {
  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          label="Decision method"
          required
          error={showErrors ? errors.adapterId : undefined}
          hint="How answers are computed. Apps you install can add more."
        >
          {(props) => (
            <Select value={draft.adapterId} onValueChange={(v) => onChange({ adapterId: v })}>
              <SelectTrigger {...props}><SelectValue placeholder="Choose a method" /></SelectTrigger>
              <SelectContent>
                {backends.map((b) => (
                  <SelectItem key={b.adapter_id} value={b.adapter_id}>
                    {b.label}{b.source === 'hook' ? ' (from an app)' : ''}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
        </Field>
        <Field label="Model family" hint="Groups related models, for example Clef. Created if new.">
          <Input value={draft.family} onChange={(e) => onChange({ family: e.target.value })} />
        </Field>
      </div>

      <fieldset className="space-y-3">
        <legend className="text-ui-text text-ink">What can this model answer?</legend>
        <p className="text-micro text-steel">Policies only use what you turn on. You can change this later.</p>
        <ul className="grid gap-3 sm:grid-cols-2">
          {CAPABILITY_FLAGS.map(({ flag, label, hint }) => {
            const id = `cap-${flag}`;
            return (
              <li key={flag} className="flex items-start gap-3">
                <Checkbox
                  id={id}
                  checked={draft.capabilities[flag]}
                  onCheckedChange={(c) => onChange({ capabilities: { ...draft.capabilities, [flag]: c === true } })}
                  aria-describedby={`${id}-hint`}
                  className="mt-0.5"
                />
                <div>
                  <Label htmlFor={id}>{label}</Label>
                  <p id={`${id}-hint`} className="text-micro text-steel">{hint}</p>
                </div>
              </li>
            );
          })}
        </ul>
        {showErrors && errors.capabilities && (
          <p role="alert" className="text-micro text-destructive">{errors.capabilities}</p>
        )}
      </fieldset>
    </div>
  );
}
