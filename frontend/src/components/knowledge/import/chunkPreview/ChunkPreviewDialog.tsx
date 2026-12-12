import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Loader2 } from 'lucide-react';
import { Dialog, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import {
  DialogScrollBody,
  DialogScrollContent,
  DialogScrollFooter,
  DialogScrollHeader,
} from '@/components/ui/dialog-scroll';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Slider } from '@/components/ui/slider';
import { cn } from '@/lib/utils';
import {
  OVERLAP_MIN,
  SIZE_MAX,
  SIZE_MIN,
  SIZE_STEP,
  averageTokens,
  clampOverlap,
  footerNote,
  formatTokens,
  maxOverlap,
  plural,
  summarize,
  type PreviewItem,
  type PreviewState,
} from './chunkPreviewHelpers';
import { useChunkPreview, type ChunkSettings } from './useChunkPreview';

export interface ChunkPreviewDialogProps {
  open: boolean;
  knowledgeSource: string;
  sourceLabel?: string;
  items: PreviewItem[];
  busy?: boolean;
  error?: string | null;
  /** Staged items that cannot be previewed (e.g. zip archives) but are still added. */
  notPreviewed?: string[];
  /** Files that failed before the preview (e.g. a damaged PDF); listed as rows and skipped on Index. */
  skipped?: { id: string; label: string; reason: string }[];
  onBack: () => void;
  onCancel: () => void;
  /** `settings` is set only when the sliders differ from the source's saved split. */
  onIndex: (settings: ChunkSettings | null) => void;
}

/** Step 2 of Add content: see how the content will be split before indexing it. */
export function ChunkPreviewDialog(props: ChunkPreviewDialogProps) {
  const { open, knowledgeSource, sourceLabel, items, busy, error, notPreviewed, skipped, onBack, onCancel, onIndex } = props;
  const [settings, setSettings] = useState<ChunkSettings | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const { states, runOcr, ocring, ocrTried } = useChunkPreview(knowledgeSource, open ? items : [], settings);

  useEffect(() => {
    if (open) {
      setSettings(null);
      setActiveId(items[0]?.id ?? null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const active = items.find((i) => i.id === activeId) ?? items[0];
  const activeState: PreviewState | undefined = active ? states[active.id] : undefined;
  const firstReady = items.map((i) => states[i.id]).find((s) => s?.status === 'ready');
  const saved = firstReady?.status === 'ready' ? { size: firstReady.data.source_chunk_size, overlap: firstReady.data.source_chunk_overlap } : null;
  const size = settings?.size ?? (firstReady?.status === 'ready' ? firstReady.data.chunk_size : 512);
  const overlap = settings?.overlap ?? (firstReady?.status === 'ready' ? firstReady.data.chunk_overlap : 50);
  const summary = useMemo(() => summarize(items, states), [items, states]);
  const changed = !!settings && !!saved && (settings.size !== saved.size || settings.overlap !== saved.overlap);
  const canIndex = !busy && summary.loading === 0 && summary.indexable > 0;

  return (
    <Dialog open={open} onOpenChange={(next) => (!next && !busy ? onCancel() : undefined)}>
      <DialogScrollContent className="sm:max-w-5xl" data-testid="chunk-preview-dialog">
        <DialogScrollHeader>
          <DialogTitle>Preview chunks{sourceLabel ? ` for "${sourceLabel}"` : ''}</DialogTitle>
          <DialogDescription>
            This is how your content will be split for search. Nothing is indexed until you choose Index.
          </DialogDescription>
          {notPreviewed && notPreviewed.length > 0 && (
            <p className="text-xs text-steel" data-testid="not-previewed">
              Not shown here: {notPreviewed.join(', ')}. {notPreviewed.length === 1 ? 'It is' : 'They are'} unpacked and indexed when you choose Index.
            </p>
          )}
        </DialogScrollHeader>
        <DialogScrollBody className="grid gap-4 py-2 md:grid-cols-[220px_minmax(0,1fr)_240px]">
          <nav aria-label="Items to index" className="space-y-2">
            <p className="text-xs font-medium uppercase tracking-wide text-steel">{items.length + (skipped?.length ?? 0) === 1 ? 'Item' : `Files (${items.length + (skipped?.length ?? 0)})`}</p>
            {items.map((item) => {
              const s = states[item.id];
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setActiveId(item.id)}
                  aria-current={item.id === active?.id}
                  data-testid={`preview-file-${item.id}`}
                  className={cn('w-full rounded-md border p-2 text-left text-sm hover:bg-muted', item.id === active?.id && 'border-ink bg-muted')}
                >
                  <span className="block truncate font-medium">{item.label}</span>
                  <span className={cn('block text-xs', s?.status === 'ready' && s.data.no_text ? 'font-medium' : 'text-steel')}>
                    {!s || s.status === 'loading'
                      ? 'Splitting…'
                      : s.status === 'error'
                        ? 'Could not read'
                        : s.data.no_text
                          ? 'No text'
                          : plural(s.data.total_chunks, 'chunk')}
                  </span>
                </button>
              );
            })}
            {skipped?.map((f) => (
              <div key={f.id} data-testid={`preview-skipped-${f.id}`} className="w-full rounded-md border border-dashed p-2 text-sm">
                <span className="block truncate font-medium">{f.label}</span>
                <span className="block text-xs text-steel">{f.reason} It will be skipped.</span>
              </div>
            ))}
          </nav>

          <section aria-live="polite" className="min-w-0 space-y-3">
            {!activeState || activeState.status === 'loading' ? (
              <div className="flex justify-center py-12">
                <Loader2 className="h-5 w-5 animate-spin text-steel-soft" />
              </div>
            ) : activeState.status === 'error' ? (
              <p className="rounded-md bg-destructive/10 p-3 text-sm" role="alert">{activeState.message}</p>
            ) : activeState.data.no_text ? (
              <div className="rounded-md bg-warning-tint p-3 text-sm" data-testid="no-text-warning">
                <p className="flex items-center gap-2 font-medium">
                  <AlertTriangle className="h-4 w-4" aria-hidden /> No text found in {active?.label}
                </p>
                <p className="mt-1 text-steel">
                  {activeState.data.ocr_available
                    ? 'This looks like a scanned image. Read it with OCR to get text, or it will be skipped.'
                    : 'This looks like a scanned image. It will be skipped unless an OCR model is set up under AI Models.'}
                </p>
                {active && ocrTried.has(active.id) && !ocring.has(active.id) ? (
                  <p className="mt-2 text-steel" data-testid="ocr-no-text">OCR found no readable text either. This item will be skipped.</p>
                ) : activeState.data.ocr_available && active && (
                  <Button type="button" size="sm" className="mt-2" disabled={ocring.has(active.id)} onClick={() => runOcr(active.id)}>
                    {ocring.has(active.id) ? 'Reading…' : 'Read with OCR'}
                  </Button>
                )}
              </div>
            ) : (
              <>
                <p className="text-xs uppercase tracking-wide text-steel">
                  {active?.label} · {plural(activeState.data.total_chunks, 'chunk')} · avg {averageTokens(activeState.data)} tokens
                  {activeState.data.used_ocr && ' · read with OCR'}
                </p>
                <ol className="space-y-2">
                  {activeState.data.chunks.map((c, i) => (
                    <li key={c.index} className="rounded-md border p-3" data-testid="preview-chunk">
                      <div className="mb-1 flex items-center justify-between gap-2 text-xs text-steel">
                        <span className="rounded bg-muted px-1.5 py-0.5 font-mono">#{c.index + 1}</span>
                        <span className="rounded bg-muted px-1.5 py-0.5 font-mono">{c.tokens} tokens</span>
                      </div>
                      <p className="whitespace-pre-wrap break-words text-sm">{c.text}</p>
                      {i > 0 && overlap > 0 && <p className="mt-2 border-t pt-1 text-xs text-steel">Up to {overlap} tokens shared with the previous chunk</p>}
                    </li>
                  ))}
                </ol>
                {activeState.data.truncated && (
                  <p className="text-xs text-steel">Showing the first {activeState.data.chunks.length} of {activeState.data.total_chunks} chunks.</p>
                )}
              </>
            )}
          </section>

          <aside className="space-y-4" aria-label="Chunking">
            <p className="text-xs font-medium uppercase tracking-wide text-steel">Chunking</p>
            <div>
              <div className="flex justify-between text-sm"><Label id="chunk-size-label" weight="normal">Chunk size</Label><span className="font-mono text-steel">{size} tokens</span></div>
              <Slider
                aria-labelledby="chunk-size-label"
                min={SIZE_MIN} max={SIZE_MAX} step={SIZE_STEP} value={[Math.min(Math.max(size, SIZE_MIN), SIZE_MAX)]}
                onValueChange={([v]) => setSettings({ size: v, overlap: clampOverlap(v, overlap) })}
                className="mt-2"
              />
              <p className="mt-1 text-xs text-steel">Smaller chunks give precise matches; larger ones keep more context.</p>
            </div>
            <div>
              <div className="flex justify-between text-sm"><Label id="chunk-overlap-label" weight="normal">Overlap</Label><span className="font-mono text-steel">{overlap} tokens</span></div>
              <Slider
                aria-labelledby="chunk-overlap-label"
                min={OVERLAP_MIN} max={maxOverlap(size)} step={10} value={[Math.min(overlap, maxOverlap(size))]}
                onValueChange={([v]) => setSettings({ size, overlap: v })}
                className="mt-2"
              />
              <p className="mt-1 text-xs text-steel">Shared text between neighbouring chunks.</p>
            </div>
            <div className="rounded-md bg-muted p-3 text-xs text-steel" data-testid="preview-totals">
              <p>Total across {plural(summary.files, 'item')}: <strong className="text-ink">{plural(summary.chunks, 'chunk')}</strong></p>
              <p>Est. embedding cost: <strong className="text-ink">~{formatTokens(summary.estTokens)} tokens</strong></p>
              <p>Updated live as you drag.</p>
            </div>
            {changed && (
              <p className="text-xs text-steel" role="note">
                This size is saved for the whole source. Documents already indexed keep their old split until you rebuild the search index.
              </p>
            )}
          </aside>
          {error && <p className="col-span-full rounded-md bg-destructive/10 p-3 text-sm" role="alert" data-testid="import-error">{error}</p>}
        </DialogScrollBody>
        <DialogScrollFooter className="items-center">
          <Button type="button" variant="outline" onClick={onBack} disabled={busy}>Back</Button>
          <span className="mr-auto text-xs text-steel">{footerNote(summary)}</span>
          <Button type="button" variant="outline" onClick={onCancel} disabled={busy}>Cancel</Button>
          <Button type="button" onClick={() => onIndex(changed ? settings : null)} disabled={!canIndex} data-testid="preview-index">
            {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
            {summary.indexable > 1 ? `Index ${summary.indexable} items` : 'Index'}
          </Button>
        </DialogScrollFooter>
      </DialogScrollContent>
    </Dialog>
  );
}
