import { useEffect, useState } from 'react';
import { Textarea } from '@/components/ui/textarea';
import { NativeSelect } from '@/components/ui/select';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import { Plus, Save, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  FIELD_TYPES,
  describeMetadataSchema,
  emptyField,
  parseAllowedValues,
  saveMetadataSchema,
  validateSchemaDraft,
  type MetadataField,
} from './metadataSchema';

interface Props {
  knowledgeSource: string;
  /** Hides editing controls for users without write access to the source. */
  canWrite: boolean;
}

/** Typed metadata fields a source's documents can carry and agents can filter on. */
export function MetadataSchemaEditor({ knowledgeSource, canWrite }: Props) {
  const [fields, setFields] = useState<MetadataField[] | null>(null);
  const [enforce, setEnforce] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    describeMetadataSchema(knowledgeSource)
      .then((r) => {
        if (!alive) return;
        setFields(r.fields);
        setEnforce(r.enforce_schema);
      })
      .catch(() => alive && setError('We could not load the metadata schema.'));
    return () => {
      alive = false;
    };
  }, [knowledgeSource]);

  if (fields === null) {
    return <p className="text-sm text-steel">{error ?? 'Loading...'}</p>;
  }

  const update = (i: number, patch: Partial<MetadataField>) =>
    setFields(fields.map((f, idx) => (idx === i ? { ...f, ...patch } : f)));

  const save = async () => {
    const problem = validateSchemaDraft(fields);
    setError(problem);
    if (problem) return;
    setSaving(true);
    try {
      const r = await saveMetadataSchema(knowledgeSource, fields, enforce);
      setFields(r.fields);
      setEnforce(r.enforce_schema);
      toast.success('Metadata schema saved');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save the schema.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-3" data-testid="metadata-schema-editor">
      <p className="text-sm text-steel">
        Declare the business fields documents can carry (for example year or department). Agents see them and can filter on them.
      </p>
      {fields.length === 0 && <p className="text-sm text-steel">No fields yet. Filters accept any value.</p>}
      {fields.map((f, i) => (
        <div key={i} className="grid gap-2 rounded-md border p-3 sm:grid-cols-3" data-testid="metadata-field-row">
          <Input aria-label="Field name" placeholder="field_name" value={f.fieldname} disabled={!canWrite}
            onChange={(e) => update(i, { fieldname: e.target.value })} />
          <NativeSelect aria-label="Type" value={f.type} disabled={!canWrite}
            onChange={(e) => update(i, { type: e.target.value as MetadataField['type'], allowed_values: [], operators: [] })}>
            {FIELD_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
          </NativeSelect>
          <div className="flex items-center gap-2">
            <Label className="flex items-center gap-1">
              <Checkbox checked={!!f.required} disabled={!canWrite}
                onCheckedChange={(v) => update(i, { required: v === true ? 1 : 0 })} />
              Required
            </Label>
            {canWrite && (
              <Button type="button" variant="ghost" size="icon" aria-label="Remove field"
                onClick={() => setFields(fields.filter((_, idx) => idx !== i))}>
                <Trash2 className="h-4 w-4" />
              </Button>
            )}
          </div>
          {f.type === 'enum' && (
            <Textarea aria-label="Allowed values" className="sm:col-span-3"
              placeholder="One allowed value per line" rows={3} disabled={!canWrite}
              defaultValue={f.allowed_values.join('\n')}
              onChange={(e) => update(i, { allowed_values: parseAllowedValues(e.target.value) })} />
          )}
          <Input aria-label="Description" className="sm:col-span-3" placeholder="What this field means (shown to agents)"
            value={f.description} disabled={!canWrite} onChange={(e) => update(i, { description: e.target.value })} />
        </div>
      ))}
      {canWrite && (
        <>
          <Label className="flex items-center gap-2">
            <Checkbox checked={enforce} onCheckedChange={(v) => setEnforce(v === true)} />
            Reject documents and filters that use other fields
          </Label>
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <div className="flex gap-2">
            <Button type="button" variant="outline" size="sm" onClick={() => setFields([...fields, emptyField()])}>
              <Plus className="mr-2 h-4 w-4" /> Add field
            </Button>
            <Button type="button" size="sm" onClick={save} disabled={saving} data-testid="save-metadata-schema">
              <Save className="mr-2 h-4 w-4" /> {saving ? 'Saving...' : 'Save fields'}
            </Button>
          </div>
        </>
      )}
    </div>
  );
}
