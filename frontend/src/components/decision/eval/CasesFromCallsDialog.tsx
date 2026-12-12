import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { casesFromCalls, type CasesFromCallsResult, type EvalCase } from '@/services/decision/decisionEvalApi';
import { safeParse, summarizeObject } from './evalFormat';

interface CasesFromCallsDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  policy: string;
  onAdd: (cases: EvalCase[]) => void;
}

/** Draft labelled cases from recorded calls. The label is the answer the call returned: review before keeping. */
export function CasesFromCallsDialog({ open, onOpenChange, policy, onAdd }: CasesFromCallsDialogProps) {
  const [surface, setSurface] = useState('');
  const [fromDate, setFromDate] = useState('');
  const [toDate, setToDate] = useState('');
  const [result, setResult] = useState<CasesFromCallsResult | null>(null);
  const [busy, setBusy] = useState(false);

  const load = async () => {
    setBusy(true);
    try {
      setResult(
        await casesFromCalls(policy, {
          surface: surface || undefined,
          from_date: fromDate || undefined,
          to_date: toDate || undefined,
          limit: 200,
        })
      );
    } catch {
      setResult(null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Add cases from recorded calls</DialogTitle>
          <DialogDescription>
            Each successful call becomes a case, labelled with the answer it returned. Check the labels before you run an evaluation. Calls whose policy did not store state are skipped.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-3 sm:grid-cols-3">
          <div className="space-y-1.5">
            <Label htmlFor="calls-surface">Surface</Label>
            <Input id="calls-surface" value={surface} onChange={(e) => setSurface(e.target.value)} placeholder="Any" />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="calls-from">From</Label>
            <Input id="calls-from" type="date" value={fromDate} onChange={(e) => setFromDate(e.target.value)} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="calls-to">To</Label>
            <Input id="calls-to" type="date" value={toDate} onChange={(e) => setToDate(e.target.value)} />
          </div>
        </div>
        <div>
          <Button variant="outline" size="sm" onClick={() => void load()} disabled={busy}>
            {busy ? 'Loading' : 'Find calls'}
          </Button>
        </div>
        {result && (
          <div className="space-y-2" data-testid="calls-preview">
            <p className="text-ui-text text-steel">
              <span className="font-mono text-ink">{result.cases.length}</span> usable of{' '}
              <span className="font-mono">{result.scanned}</span> calls, <span className="font-mono">{result.skipped}</span> skipped.
            </p>
            <ul className="max-h-48 space-y-1 overflow-y-auto rounded border border-line p-2 text-meta">
              {result.cases.slice(0, 20).map((c, i) => (
                <li key={i} className="truncate font-mono">
                  {summarizeObject(safeParse(c.state_json, {}), 40)} → {summarizeObject(safeParse(c.expected_json, {}), 40)}
                </li>
              ))}
            </ul>
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Close
          </Button>
          <Button
            disabled={!result || result.cases.length === 0}
            onClick={() => {
              if (!result) return;
              onAdd(result.cases);
              setResult(null);
              onOpenChange(false);
            }}
          >
            Add {result?.cases.length ?? 0} cases
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
