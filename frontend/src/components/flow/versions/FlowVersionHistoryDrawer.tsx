import { useCallback, useEffect, useRef, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet';
import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { toast } from '@/lib/toast';
import { diffFlowVersions, listFlowVersions, restoreFlowVersionToDraft, rollbackFlowVersion } from './flowVersionApi';
import { FlowVersionDiffView } from './FlowVersionDiffView';
import type { FlowVersionDiff, FlowVersionSummary } from './flowVersion.types';

interface Props {
  flowId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Editors only: without it the drawer is read-only (no rollback or restore buttons). */
  canManage: boolean;
  /** Called after a rollback or restore changed the flow, so the editor can reload it. */
  onApplied?: () => void;
  stepName?: (id: string) => string | undefined;
}

const errText = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong');

/** A readable local date and time, or the raw text when it is not a date. */
export function formatPublishedAt(value?: string | null): string | null {
  if (!value) return null;
  const d = new Date(value.includes('T') ? value : value.replace(' ', 'T'));
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

/** Publication history of a flow: compare any version with the current flow, restore it to the draft, or roll back and publish it. */
export function FlowVersionHistoryDrawer({ flowId, open, onOpenChange, canManage, onApplied, stepName }: Props) {
  const [versions, setVersions] = useState<FlowVersionSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [diff, setDiff] = useState<FlowVersionDiff | null>(null);
  const [diffBusy, setDiffBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const latest = useRef<number | null>(null);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    setVersions(null);
    setError(null);
    setSelected(null);
    setDiff(null);
    listFlowVersions(flowId).then((rows) => alive && setVersions(rows)).catch((e) => alive && setError(errText(e)));
    return () => { alive = false; };
  }, [open, flowId]);

  const compare = useCallback(async (n: number) => {
    latest.current = n;
    setSelected(n);
    setDiff(null);
    setDiffBusy(true);
    try {
      const d = await diffFlowVersions(flowId, n, 'current');
      if (latest.current === n) setDiff(d);
    } catch (e) {
      if (latest.current === n) toast.error('Could not compare the versions', { description: errText(e) });
    } finally {
      if (latest.current === n) setDiffBusy(false);
    }
  }, [flowId]);

  const restore = async () => {
    if (selected == null) return;
    setBusy(true);
    try {
      await restoreFlowVersionToDraft(flowId, selected);
      toast.success(`Version ${selected} restored to the draft`);
      onApplied?.();
      onOpenChange(false);
    } catch (e) {
      toast.error('Could not restore the version', { description: errText(e) });
    } finally {
      setBusy(false);
    }
  };

  const rollback = async () => {
    if (selected == null) return;
    setBusy(true);
    try {
      await rollbackFlowVersion(flowId, selected, note);
      toast.success(`Rolled back to version ${selected} and published`);
      setConfirming(false);
      setNote('');
      onApplied?.();
      onOpenChange(false);
    } catch (e) {
      toast.error('Could not roll back', { description: errText(e) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <Sheet open={open} onOpenChange={onOpenChange}>
        <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg" data-testid="flow-version-drawer">
          <SheetHeader>
            <SheetTitle>Version history</SheetTitle>
            <SheetDescription>Every publish is kept. Pick one to compare it with the flow as it is now.</SheetDescription>
          </SheetHeader>
          <div className="mt-4 grid gap-3">
            {error && <p className="text-sm text-destructive" role="alert" data-testid="flow-version-error">{error}</p>}
            {!versions && !error && <Loader2 className="h-4 w-4 animate-spin" aria-label="Loading" />}
            {versions?.length === 0 && <p className="text-sm text-muted-foreground" data-testid="flow-version-empty">Nothing has been published yet.</p>}
            <ul className="grid gap-1.5">
              {versions?.map((v) => (
                <li key={v.name}>
                  <button
                    type="button"
                    className={`w-full rounded-md border p-2 text-left text-sm ${selected === v.version_number ? 'border-primary bg-muted' : ''}`}
                    data-testid={`flow-version-row-${v.version_number}`}
                    onClick={() => void compare(v.version_number)}
                  >
                    <span className="font-medium">Version {v.version_number}</span>
                    {Boolean(v.rolled_back_from) && <span className="text-muted-foreground"> (rollback of {v.rolled_back_from})</span>}
                    <span className="block text-xs text-muted-foreground">
                      {[v.published_by, formatPublishedAt(v.published_at), v.node_count != null ? `${v.node_count} steps` : null].filter(Boolean).join(' · ')}
                    </span>
                    {v.note && <span className="block text-xs">{v.note}</span>}
                  </button>
                </li>
              ))}
            </ul>
            {selected != null && (
              <div className="grid gap-3 border-t pt-3" data-testid="flow-version-detail">
                <h3 className="text-sm font-semibold">Version {selected} compared with now</h3>
                {diffBusy && <Loader2 className="h-4 w-4 animate-spin" aria-label="Comparing" />}
                {diff && <FlowVersionDiffView diff={diff} stepName={stepName} />}
                {canManage && (
                  <div className="flex flex-wrap gap-2">
                    <Button variant="outline" size="sm" disabled={busy} onClick={() => void restore()} data-testid="flow-version-restore">
                      Restore to draft
                    </Button>
                    <Button size="sm" disabled={busy} onClick={() => setConfirming(true)} data-testid="flow-version-rollback">
                      Rollback &amp; publish
                    </Button>
                  </div>
                )}
              </div>
            )}
          </div>
        </SheetContent>
      </Sheet>
      <AlertDialog open={confirming} onOpenChange={(next) => !busy && setConfirming(next)}>
        <AlertDialogContent data-testid="flow-version-rollback-confirm">
          <AlertDialogHeader>
            <AlertDialogTitle>Roll back to version {selected} and publish?</AlertDialogTitle>
            <AlertDialogDescription>
              The flow goes live with this version now. Runs already in progress keep the version they started with. History is kept: this adds a new version.
            </AlertDialogDescription>
          </AlertDialogHeader>
          {diff && <FlowVersionDiffView diff={diff} stepName={stepName} />}
          <Textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} placeholder="Note (optional)" aria-label="Note" data-testid="flow-version-rollback-note" />
          <AlertDialogFooter>
            <AlertDialogCancel disabled={busy} data-testid="flow-version-rollback-cancel">Cancel</AlertDialogCancel>
            <Button disabled={busy} onClick={() => void rollback()} data-testid="flow-version-rollback-go">
              {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}Rollback &amp; publish
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
