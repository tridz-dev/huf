import { useEffect, useState } from 'react';
import { db } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import type { PolicyDefinition } from '@/components/decision/policyDefinition';
import { Label } from '../../../ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../../../ui/select';
import { policyChoices } from '../../decision/decisionRouterModel';

export interface PolicyOption {
  name: string;
  policy_name?: string;
  purpose?: string;
}

export interface PolicyPickerProps {
  value: string;
  onChange: (policy: string) => void;
  /** Called with the chosen policy's definition once loaded (null while unknown or when it is gone). */
  onDefinition?: (def: PolicyDefinition | null, known: boolean) => void;
  disabled?: boolean;
  id?: string;
}

/** Looks up the published, enabled policies live and loads the questions of the chosen one. Reused by Automations. */
export function PolicyPicker({ value, onChange, onDefinition, disabled, id = 'policy-picker' }: PolicyPickerProps) {
  const [options, setOptions] = useState<PolicyOption[] | null>(null);
  const [def, setDef] = useState<PolicyDefinition | null>(null);

  useEffect(() => {
    let live = true;
    Promise.resolve(
      db.getDocList(doctype['Decision Policy'], {
        fields: ['name', 'policy_name', 'purpose'],
        filters: [['enabled', '=', 1], ['current_version', '!=', '']],
        orderBy: { field: 'modified', order: 'desc' },
        limit: 200,
      }),
    )
      .then((rows) => live && setOptions(rows as PolicyOption[]))
      .catch(() => live && setOptions([]));
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => {
    let live = true;
    if (!value) {
      setDef(null);
      onDefinition?.(null, false);
      return;
    }
    Promise.resolve(db.getDoc(doctype['Decision Policy'], value))
      .then((doc) => {
        const raw = (doc as { definition_json?: string }).definition_json;
        const parsed = raw ? (JSON.parse(raw) as PolicyDefinition) : null;
        if (!live) return;
        setDef(parsed);
        onDefinition?.(parsed, true);
      })
      .catch(() => {
        if (!live) return;
        setDef(null);
        onDefinition?.(null, false);
      });
    return () => {
      live = false;
    };
    // onDefinition is a callback from the parent; re-running on its identity would loop.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  const choices = policyChoices(def);
  const listed = (options ?? []).some((o) => o.name === value);
  return (
    <div className="space-y-1" data-testid="policy-picker">
      <Label htmlFor={id} size="sm">Decision policy</Label>
      <Select value={value || undefined} onValueChange={onChange} disabled={disabled}>
        <SelectTrigger id={id} data-testid="policy-picker-trigger">
          <SelectValue placeholder={options === null ? 'Loading policies' : 'Choose a published policy'} />
        </SelectTrigger>
        <SelectContent>
          {value && options && !listed ? <SelectItem value={value}>{value} (not published)</SelectItem> : null}
          {(options ?? []).map((o) => (
            <SelectItem key={o.name} value={o.name}>{o.policy_name || o.name}</SelectItem>
          ))}
        </SelectContent>
      </Select>
      {options && options.length === 0 ? <p className="text-meta text-muted-foreground" data-testid="policy-picker-empty">No published policies yet. Publish one under Decisions first.</p> : null}
      {def && choices.length > 0 ? (
        <p className="text-meta text-muted-foreground" data-testid="policy-picker-choices">Answers: {choices.map((c) => c.value).join(', ')}</p>
      ) : null}
    </div>
  );
}
