import { useState } from 'react';
import { Check, Loader2, X } from 'lucide-react';
import { useFormContext } from 'react-hook-form';
import { Button } from '@/components/ui/button';
import { testConnection, type ConnectionResult } from '@/services/knowledge/problemsApi';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import type { KnowledgeSourceFormValues } from '../types';

/** "Test connection" with an inline Connected / failed result. Uses the values typed so far; saves nothing. */
export function ConnectionTest() {
  const form = useFormContext<KnowledgeSourceFormValues>();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ConnectionResult | null>(null);

  const run = async () => {
    setBusy(true);
    setResult(null);
    try {
      const v = form.getValues();
      setResult(await testConnection({ ...v, advanced_config: v.advanced_config ?? {} }));
    } catch (e) {
      setResult({ ok: false, ms: 0, message: getFrappeErrorMessage(e) || 'Could not run the test.' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-wrap items-center gap-3" data-testid="connection-test">
      <Button type="button" size="sm" variant="outline" onClick={() => void run()} disabled={busy}>
        {busy && <Loader2 className="mr-1.5 size-3.5 animate-spin" aria-hidden />}
        Test connection
      </Button>
      {result && (
        <span role="status" className={`flex items-center gap-1.5 text-xs ${result.ok ? 'text-good' : 'text-destructive'}`}>
          {result.ok ? <Check className="size-3.5" aria-hidden /> : <X className="size-3.5" aria-hidden />}
          {result.ok ? `Connected · ${result.ms} ms` : result.message || 'Could not connect.'}
        </span>
      )}
    </div>
  );
}
