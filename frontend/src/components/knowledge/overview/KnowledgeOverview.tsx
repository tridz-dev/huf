/** Knowledge > Overview (n01): health, ingestion, retrieval quality, usage and cost, missed queries. */
import { useState } from 'react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { retryFailedInputs } from '@/services/knowledge/insightsApi';
import { HealthPanel, IngestionPanel } from './HealthIngestion';
import { CitationsPanel, MissedPanel, RetrievalPanel, UsagePanel } from './RetrievalUsage';
import { useOverview } from './useOverview';

export function KnowledgeOverview() {
  const [days, setDays] = useState(7);
  const { data, error, loading, reload } = useOverview(days);
  const [retrying, setRetrying] = useState(false);

  const retry = async (inputs?: string[]) => {
    setRetrying(true);
    try {
      const res = await retryFailedInputs(inputs);
      toast.success(`${res.queued.length} ${res.queued.length === 1 ? 'document' : 'documents'} queued again`);
      reload();
    } catch (e) {
      toast.error(getFrappeErrorMessage(e) || 'Could not retry');
    } finally {
      setRetrying(false);
    }
  };

  return (
    <div className="space-y-4 px-6 py-4" data-testid="knowledge-overview">
      <div className="flex justify-end">
        <Select value={String(days)} onValueChange={(v) => setDays(Number(v))}>
          <SelectTrigger className="w-40" aria-label="Period"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="7">Last 7 days</SelectItem>
            <SelectItem value="30">Last 30 days</SelectItem>
            <SelectItem value="90">Last 90 days</SelectItem>
          </SelectContent>
        </Select>
      </div>
      {error ? (
        <div role="alert" className="flex items-center gap-3 text-ui-text text-destructive">
          {error}
          <Button size="sm" variant="outline" onClick={reload}>Try again</Button>
        </div>
      ) : loading && !data ? (
        <div className="space-y-4" aria-busy="true">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-40 w-full" />)}</div>
      ) : data ? (
        <>
          <HealthPanel health={data.health} />
          <div className="grid gap-4 lg:grid-cols-2">
            <IngestionPanel ingestion={data.ingestion} onRetry={retry} retrying={retrying} />
            <RetrievalPanel retrieval={data.retrieval} />
          </div>
          <div className="grid gap-4 lg:grid-cols-3">
            <UsagePanel usage={data.usage} />
            <CitationsPanel citations={data.citations} />
            <MissedPanel missed={data.missed} />
          </div>
        </>
      ) : null}
    </div>
  );
}
