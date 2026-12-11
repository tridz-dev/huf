import { useEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { copyText } from '@/lib/clipboard';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { NativeSelect } from '@/components/ui/select';
import { Textarea } from '@/components/ui/textarea';
import { importCases, type EvalImportResult } from '@/services/decision/decisionEvalApi';
import { db } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import type { PolicyDefinition } from '../policyDefinition';
import { buildCsvTemplate, stateKeysFromBindings } from './evalFormat';

const MAX_BYTES = 1_000_000;

interface CsvImportDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  evalSet: string;
  questions: Record<string, string>;
  /** Decision Policy of the set: its bindings name the state columns of the template. */
  policy?: string;
  onImported: (result: EvalImportResult) => void;
}

/** Splits CSV text into rows, honouring quoted newlines, for the preview only. */
export function previewCsv(text: string, max = 5): { header: string[]; rows: string[][]; total: number } {
  const records: string[][] = [];
  let field = '';
  let row: string[] = [];
  let quoted = false;
  const source = text.replace(/^﻿/, '');
  const push = () => {
    row.push(field);
    field = '';
  };
  for (let i = 0; i < source.length; i += 1) {
    const ch = source[i];
    if (quoted) {
      if (ch === '"' && source[i + 1] === '"') {
        field += '"';
        i += 1;
      } else if (ch === '"') quoted = false;
      else field += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === ',') push();
    else if (ch === '\n' || ch === '\r') {
      if (ch === '\r' && source[i + 1] === '\n') i += 1;
      push();
      if (row.some((c) => c.trim())) records.push(row);
      row = [];
    } else field += ch;
  }
  if (field || row.length) {
    push();
    if (row.some((c) => c.trim())) records.push(row);
  }
  const [header = [], ...rest] = records;
  return { header, rows: rest.slice(0, max), total: rest.length };
}

/** Paste or choose a CSV file, preview it, then import. Row errors are listed, not thrown. */
export function CsvImportDialog({ open, onOpenChange, evalSet, questions, policy, onImported }: CsvImportDialogProps) {
  const [text, setText] = useState('');
  const [mode, setMode] = useState<'append' | 'replace'>('append');
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<EvalImportResult['errors']>([]);
  const fileRef = useRef<HTMLInputElement>(null);
  const preview = useMemo(() => (text.trim() ? previewCsv(text) : null), [text]);
  const tooLarge = text.length > MAX_BYTES;
  const [stateKeys, setStateKeys] = useState<string[]>([]);
  useEffect(() => {
    if (!open || !policy) return;
    let live = true;
    Promise.resolve(db.getDoc(doctype['Decision Policy'], policy))
      .then((doc) => {
        const raw = (doc as { definition_json?: string }).definition_json;
        const def = raw ? (JSON.parse(raw) as PolicyDefinition) : null;
        if (live) setStateKeys(stateKeysFromBindings(def?.state_bindings));
      })
      .catch(() => live && setStateKeys([]));
    return () => {
      live = false;
    };
  }, [open, policy]);
  const template = useMemo(() => buildCsvTemplate(questions, stateKeys), [questions, stateKeys]);

  const readFile = (file: File | undefined) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => setText(String(reader.result ?? ''));
    reader.readAsText(file);
  };

  const submit = async () => {
    setBusy(true);
    setErrors([]);
    try {
      const result = await importCases(evalSet, text, mode);
      setErrors(result.errors);
      onImported(result);
      if (result.errors.length === 0) {
        toast.success(`Imported ${result.imported} cases`);
        setText('');
        onOpenChange(false);
      } else {
        toast.warning(`Imported ${result.imported} cases, ${result.errors.length} problems`);
      }
    } catch {
      // handleFrappeError already surfaced the message.
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Import cases from CSV</DialogTitle>
          <DialogDescription>
            One row per case. Use <span className="font-mono">state.&lt;key&gt;</span> columns for the input (dots nest, so{' '}
            <span className="font-mono">state.ticket.subject</span> becomes <span className="font-mono">ticket.subject</span>; or use one{' '}
            <span className="font-mono">state</span> column holding a JSON object) and{' '}
            <span className="font-mono">expected.&lt;question&gt;</span> columns for the labels. Optional columns: candidates (a|b|c), tags, weight.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <Label htmlFor="csv-template">Template header and sample row</Label>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={async () => {
                  if (await copyText(template)) toast.success('Copied');
                  else toast.error("Couldn't copy. Select the text and copy it yourself.");
                }}
              >
                Copy template
              </Button>
            </div>
            <Textarea
              id="csv-template"
              readOnly
              rows={3}
              wrap="off"
              value={template}
              onFocus={(e) => e.currentTarget.select()}
              className="resize-none overflow-x-auto font-mono text-meta"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="csv-text">CSV</Label>
            <Textarea
              id="csv-text"
              rows={7}
              className="font-mono text-meta"
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Paste CSV here"
            />
            <div className="flex items-center gap-3">
              <Input
                ref={fileRef}
                type="file"
                accept=".csv,text/csv,text/plain"
                className="sr-only"
                aria-label="Choose CSV file"
                onChange={(e) => readFile(e.target.files?.[0])}
              />
              <Button type="button" variant="outline" size="sm" onClick={() => fileRef.current?.click()}>
                Choose file
              </Button>
              {tooLarge && <span className="text-meta text-destructive">This file is over 1 MB. Split it and import in parts.</span>}
            </div>
          </div>

          {preview && (
            <div className="space-y-1.5" data-testid="csv-preview">
              <p className="text-ui-text text-steel">
                Preview: first {preview.rows.length} of <span className="font-mono">{preview.total}</span> rows
              </p>
              <div className="overflow-x-auto rounded border border-line">
                <table className="w-full text-meta">
                  <thead>
                    <tr>
                      {preview.header.map((h, i) => (
                        <th key={i} scope="col" className="whitespace-nowrap p-2 text-left font-mono font-medium text-steel">
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {preview.rows.map((r, i) => (
                      <tr key={i} className="border-t border-line">
                        {preview.header.map((_, c) => (
                          <td key={c} className="max-w-[14rem] truncate p-2 font-mono">
                            {r[c] ?? ''}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="flex items-center gap-2">
            <Label htmlFor="csv-mode">When the set already has cases</Label>
            <NativeSelect id="csv-mode" size="sm" value={mode} onChange={(e) => setMode(e.target.value as 'append' | 'replace')}>
              <option value="append">Add to them</option>
              <option value="replace">Replace them</option>
            </NativeSelect>
          </div>

          {errors.length > 0 && (
            <div role="alert" className="rounded border border-destructive/40 p-3" data-testid="csv-errors">
              <p className="text-ui-text font-medium text-destructive">{errors.length} rows were skipped</p>
              <ul className="mt-1 max-h-40 space-y-0.5 overflow-y-auto text-meta text-steel">
                {errors.map((e, i) => (
                  <li key={i}>
                    Row <span className="font-mono">{e.row}</span>, <span className="font-mono">{e.column}</span>: {e.message}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Close
          </Button>
          <Button onClick={() => void submit()} disabled={busy || !text.trim() || tooLarge}>
            {busy ? 'Importing' : 'Import'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
