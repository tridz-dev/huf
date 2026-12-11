import { useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Field } from '@/components/ui/field';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import {
  CAPABILITY_KINDS,
  listTargets,
  publishCapability,
  type ApprovalMode,
  type CapabilityKind,
  type CapabilityVisibility,
  type TargetOption,
} from '@/services/external/capabilityApi';
import { validatePublishForm, type PublishErrors, type PublishFormValues } from './publishForm';

const EMPTY: PublishFormValues = {
  capability_key: '', title: '', description: '', target_type: 'Procedure', target_name: '',
  input_schema: '', output_schema: '', requires_approval: 'Always', visibility: 'Private',
};

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onPublished: () => void;
}

export function PublishCapabilityDialog({ open, onOpenChange, onPublished }: Props) {
  const [values, setValues] = useState<PublishFormValues>(EMPTY);
  const [targets, setTargets] = useState<TargetOption[]>([]);
  const [targetsError, setTargetsError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState(false);
  const [saving, setSaving] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setValues(EMPTY);
      setSubmitted(false);
      setServerError(null);
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    let live = true;
    setTargets([]);
    setTargetsError(null);
    listTargets(values.target_type)
      .then((rows) => live && setTargets(rows))
      .catch((e) => live && setTargetsError(getFrappeErrorMessage(e)));
    return () => {
      live = false;
    };
  }, [open, values.target_type]);

  const errors = useMemo(() => validatePublishForm(values), [values]);
  const set = <K extends keyof PublishFormValues>(key: K, value: PublishFormValues[K]) =>
    setValues((prev) => ({ ...prev, [key]: value }));
  const shown = (k: keyof PublishErrors) => (submitted ? errors[k] : undefined);

  const submit = async () => {
    setSubmitted(true);
    if (Object.keys(errors).length) return;
    setSaving(true);
    setServerError(null);
    try {
      await publishCapability({
        ...values,
        capability_key: values.capability_key.trim(),
        title: values.title.trim(),
      });
      toast.success('Capability published. Switch it on when you are ready.');
      onPublished();
      onOpenChange(false);
    } catch (e) {
      setServerError(getFrappeErrorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !saving && onOpenChange(next)}>
      <DialogContent className="flex flex-col gap-4 overflow-hidden sm:max-w-[640px]" data-testid="publish-dialog">
        <DialogHeader>
          <DialogTitle>Publish a capability</DialogTitle>
          <DialogDescription>
            Expose an existing procedure, flow, agent or knowledge source to external MCP clients. It stays off until you enable it.
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto pr-1" data-testid="publish-dialog-body">
          <Field label="What to publish" id="cap-kind">
            {() => (
              <RadioGroup
                aria-label="What to publish"
                className="flex flex-wrap gap-4"
                value={values.target_type}
                onValueChange={(v) => setValues((p) => ({ ...p, target_type: v as CapabilityKind, target_name: '' }))}
              >
                {CAPABILITY_KINDS.map((k) => (
                  <div key={k} className="flex items-center gap-2">
                    <RadioGroupItem value={k} id={`kind-${k}`} />
                    <Label htmlFor={`kind-${k}`}>{k}</Label>
                  </div>
                ))}
              </RadioGroup>
            )}
          </Field>
          <Field label="Source" required error={shown('target_name') || targetsError}>
            <Select value={values.target_name} onValueChange={(v) => set('target_name', v)}>
              <SelectTrigger aria-label="Source"><SelectValue placeholder={`Choose a ${values.target_type.toLowerCase()}`} /></SelectTrigger>
              <SelectContent>
                {targets.map((t) => <SelectItem key={t.value} value={t.value}>{t.label}</SelectItem>)}
              </SelectContent>
            </Select>
          </Field>
          <Field label="Name" required hint="Clients call it by this name, for example orders.lookup." error={shown('capability_key')}>
            <Input value={values.capability_key} onChange={(e) => set('capability_key', e.target.value)} placeholder="orders.lookup" />
          </Field>
          <Field label="Title" required error={shown('title')}>
            <Input value={values.title} onChange={(e) => set('title', e.target.value)} />
          </Field>
          <Field label="Description" hint="Shown to clients so they know when to use it.">
            <Textarea rows={2} value={values.description} onChange={(e) => set('description', e.target.value)} />
          </Field>
          <Field label="Input schema" hint="JSON Schema with a top-level object. Leave empty to derive it from the source." error={shown('input_schema')}>
            <Textarea rows={5} className="font-mono text-xs" value={values.input_schema} onChange={(e) => set('input_schema', e.target.value)} placeholder='{"type": "object", "properties": {}}' />
          </Field>
          <Field label="Output schema" hint="Optional. When it lists properties, results are cut down to them." error={shown('output_schema')}>
            <Textarea rows={4} className="font-mono text-xs" value={values.output_schema} onChange={(e) => set('output_schema', e.target.value)} />
          </Field>
          <Field label="Approval" hint="With approval, each call waits until the requesting user approves it in Huf.">
            {() => (
              <RadioGroup
                aria-label="Approval"
                className="flex flex-wrap gap-4"
                value={values.requires_approval}
                onValueChange={(v) => set('requires_approval', v as ApprovalMode)}
              >
                <div className="flex items-center gap-2"><RadioGroupItem value="Always" id="appr-always" /><Label htmlFor="appr-always">Require approval</Label></div>
                <div className="flex items-center gap-2"><RadioGroupItem value="Never" id="appr-never" /><Label htmlFor="appr-never">No approval</Label></div>
              </RadioGroup>
            )}
          </Field>
          <Field label="Who can see it" hint="Callers also need permission on the source itself.">
            {() => (
              <RadioGroup
                aria-label="Visibility"
                className="flex flex-wrap gap-4"
                value={values.visibility}
                onValueChange={(v) => set('visibility', v as CapabilityVisibility)}
              >
                <div className="flex items-center gap-2"><RadioGroupItem value="Private" id="vis-private" /><Label htmlFor="vis-private">Only me</Label></div>
                <div className="flex items-center gap-2"><RadioGroupItem value="Site" id="vis-site" /><Label htmlFor="vis-site">Any signed-in user</Label></div>
              </RadioGroup>
            )}
          </Field>
          {serverError && <p role="alert" className="text-sm text-destructive">{serverError}</p>}
        </div>
        <DialogFooter className="shrink-0 border-t pt-4" data-testid="publish-dialog-footer">
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={saving}>Cancel</Button>
          <Button onClick={submit} disabled={saving}>{saving ? 'Publishing...' : 'Publish'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
