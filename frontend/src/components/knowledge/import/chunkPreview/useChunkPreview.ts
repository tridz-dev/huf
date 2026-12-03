import { useEffect, useRef, useState } from 'react';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { friendlyUploadError } from '../importHelpers';
import { previewChunks } from '@/services/knowledge/previewApi';
import type { PreviewItem, PreviewState } from './chunkPreviewHelpers';

const DEBOUNCE_MS = 300;

/** Plain-words reason a preview failed; a damaged PDF is named as such, never a raw traceback. */
export function previewErrorMessage(e: unknown): string {
  const friendly = friendlyUploadError((e as { originalError?: unknown })?.originalError ?? e);
  if (friendly.startsWith('This PDF looks damaged')) return 'This PDF looks damaged or is not a real PDF. It will be skipped.';
  return getFrappeErrorMessage(e) || 'Could not preview this content';
}

export interface ChunkSettings {
  size: number;
  overlap: number;
}

/**
 * Split every item with the given settings. Re-runs (debounced) when the sliders move,
 * so the cards re-split live. `settings` null means "use the source's saved settings".
 */
export function useChunkPreview(knowledgeSource: string, items: PreviewItem[], settings: ChunkSettings | null) {
  const [states, setStates] = useState<Record<string, PreviewState>>({});
  const [ocrIds, setOcrIds] = useState<Set<string>>(new Set());
  const [ocrPending, setOcrPending] = useState<Set<string>>(new Set());
  const run = useRef(0);
  const settle = (id: string) =>
    setOcrPending((cur) => {
      if (!cur.has(id)) return cur;
      const next = new Set(cur);
      next.delete(id);
      return next;
    });

  useEffect(() => {
    if (items.length === 0) return;
    const mine = ++run.current;
    setStates((cur) => Object.fromEntries(items.map((i) => [i.id, cur[i.id]?.status === 'ready' ? cur[i.id] : { status: 'loading' as const }])));
    const timer = setTimeout(() => {
      items.forEach((item) => {
        previewChunks({
          knowledge_source: knowledgeSource,
          file: item.file,
          text: item.text,
          url: item.url,
          chunk_size: settings?.size,
          chunk_overlap: settings?.overlap,
          use_ocr: ocrIds.has(item.id),
        })
          .then((data) => {
            if (run.current !== mine) return;
            setStates((cur) => ({ ...cur, [item.id]: { status: 'ready', data } }));
            settle(item.id);
          })
          .catch((e) => {
            if (run.current !== mine) return;
            setStates((cur) => ({ ...cur, [item.id]: { status: 'error', message: previewErrorMessage(e) } }));
            settle(item.id);
          });
      });
    }, DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [knowledgeSource, items, settings?.size, settings?.overlap, ocrIds]);

  /** Read a scanned file with the OCR model, then re-split it. */
  const runOcr = (id: string) => {
    setOcrPending((cur) => new Set(cur).add(id));
    setOcrIds((cur) => new Set(cur).add(id));
  };
  /** `ocring`: OCR request in flight. `ocrTried`: OCR already ran for this item. */
  return { states, runOcr, ocring: ocrPending, ocrTried: ocrIds };
}
