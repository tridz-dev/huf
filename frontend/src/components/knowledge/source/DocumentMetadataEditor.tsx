import { useState } from 'react';
import { Textarea } from '@/components/ui/textarea';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { parseMetadataText, setInputMetadata } from './metadataSchema';

interface Props {
  knowledgeInput: string;
  /** Current metadata_json text of the document. */
  value?: string | null;
  canWrite: boolean;
  onSaved?: () => void;
}

function prettyMetadata(value?: string | null): string {
  if (!value) return '';
  try {
    return JSON.stringify(JSON.parse(value), null, 2);
  } catch {
    return value;
  }
}

/** Edit one document's metadata as JSON; the server validates against the source schema. */
export function DocumentMetadataEditor({ knowledgeInput, value, canWrite, onSaved }: Props) {
  const [text, setText] = useState(() => prettyMetadata(value));
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const save = async () => {
    const parsed = parseMetadataText(text);
    if (parsed.error) return setError(parsed.error);
    setSaving(true);
    try {
      await setInputMetadata(knowledgeInput, parsed.value ?? {});
      setError(null);
      toast.success('Metadata saved. Re-process the document to apply it to search.');
      onSaved?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save metadata.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="mt-4 space-y-2" data-testid="document-metadata">
      <p className="text-sm font-medium">Metadata</p>
      <Textarea aria-label="Document metadata" className="font-mono text-xs"
        rows={5} value={text} readOnly={!canWrite} placeholder='{"year": 2024}' onChange={(e) => setText(e.target.value)} />
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {canWrite && (
        <Button type="button" size="sm" onClick={save} disabled={saving}>{saving ? 'Saving...' : 'Save metadata'}</Button>
      )}
    </div>
  );
}
