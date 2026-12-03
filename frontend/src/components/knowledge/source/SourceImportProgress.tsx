import { Button } from '@/components/ui/button';
import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { ProgressRow } from '@/components/patterns';
import { ProgressAnnouncer } from '@/components/a11y/ProgressAnnouncer';
import { ConfirmActionDialog } from '../import/ConfirmActionDialog';
import { useIngestionPolling, isActiveIngestion } from '../import/useIngestionPolling';
import { ingestionOrigin } from '../import/ingestionOrigin';
import { cancelIngestion, type IngestionStatusResult } from '@/services/knowledgeApi';
import { getFrappeErrorMessage } from '@/lib/frappe-error';

export interface ImportSummary {
  label: string;
  done: number;
  total: number;
}

export interface SourceImportProgressProps {
  ingestion: string;
  onFinished: (result: IngestionStatusResult) => void;
  onViewDetails: (ingestion: string) => void;
  onProgress?: (summary: ImportSummary | null) => void;
}

/** Live status for the page header. Null when nothing is running. total 0 = still finding files. */
export function importSummary(data: IngestionStatusResult | null | undefined): ImportSummary | null {
  if (!data || !isActiveIngestion(data.ingestion.status)) return null;
  const { counts, ingestion: header } = data;
  if (header.status === 'Scanning' || counts.total === 0) {
    return { label: 'Finding files', done: header.total_items, total: 0 };
  }
  return { label: 'Importing', done: counts.indexed + counts.error + counts.skipped, total: counts.total };
}

/** Spoken result once the run is no longer active: counts, with failures called out. Null while running. */
export function importDoneText(data: IngestionStatusResult | null | undefined): string | null {
  if (!data || isActiveIngestion(data.ingestion.status)) return null;
  const { indexed, error, skipped } = data.counts;
  const stopped = data.ingestion.status === 'Cancelled';
  const parts = [`${indexed} indexed`, `${error} failed`];
  if (skipped > 0) parts.push(`${skipped} skipped`);
  return `${stopped ? 'Import stopped' : 'Import finished'}: ${parts.join(', ')}.`;
}

export function SourceImportProgress({ ingestion, onFinished, onViewDetails, onProgress }: SourceImportProgressProps) {
  const { data, refresh, retry, lostMessage } = useIngestionPolling(ingestion, onFinished);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [cancelling, setCancelling] = useState(false);

  const summary = importSummary(data);
  const label = summary?.label;
  const done = summary?.done;
  const total = summary?.total;
  useEffect(() => {
    onProgress?.(label === undefined ? null : { label, done: done ?? 0, total: total ?? 0 });
  }, [label, done, total, onProgress]);

  if (lostMessage) {
    return (
      <div role="alert" className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-ui-text text-steel">
        <span>{lostMessage}</span>
        <Button size="sm" variant="outline" onClick={retry}>Retry</Button>
      </div>
    );
  }
  if (data && !summary) {
    const doneText = importDoneText(data);
    return doneText ? <ProgressAnnouncer label="Importing" doneText={doneText} /> : null;
  }
  if (!data || !summary) return null;

  const problems = data.counts.error + data.counts.skipped;
  const doCancel = async () => {
    setCancelling(true);
    try {
      await cancelIngestion(ingestion);
      toast.success('Import stopped. Files already indexed stay.');
      setConfirmOpen(false);
      await refresh();
    } catch (e) {
      toast.error(getFrappeErrorMessage(e) || 'Could not stop the import');
    } finally {
      setCancelling(false);
    }
  };

  return (
    <>
      <ProgressAnnouncer label={summary.label} percent={summary.total ? Math.round((summary.done / summary.total) * 100) : undefined} />
      <ProgressRow
        label={summary.label}
        source={ingestionOrigin(data.ingestion) || undefined}
        done={summary.done}
        total={summary.total || undefined}
        noun="files"
        onCancel={() => setConfirmOpen(true)}
        secondary={problems > 0 ? { label: 'View details', onClick: () => onViewDetails(ingestion) } : undefined}
      />
      <ConfirmActionDialog
        open={confirmOpen}
        onOpenChange={setConfirmOpen}
        title="Stop this import?"
        description="Files already indexed stay. Files not yet read are left out."
        confirmLabel="Stop import"
        cancelLabel="Keep going"
        destructive
        busy={cancelling}
        onConfirm={doCancel}
      />
    </>
  );
}
