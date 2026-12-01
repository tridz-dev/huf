import { useEffect, useRef, useState } from 'react';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { previewChunks } from '@/services/knowledge/previewApi';
import type { PreviewItem, PreviewState } from './chunkPreviewHelpers';

const DEBOUNCE_MS = 300;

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
  const run = useRef(0);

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
            if (run.current === mine) setStates((cur) => ({ ...cur, [item.id]: { status: 'ready', data } }));
          })
          .catch((e) => {
            if (run.current === mine)
              setStates((cur) => ({ ...cur, [item.id]: { status: 'error', message: getFrappeErrorMessage(e) || 'Could not preview this content' } }));
          });
      });
    }, DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [knowledgeSource, items, settings?.size, settings?.overlap, ocrIds]);

  /** Read a scanned file with the OCR model, then re-split it. */
  const runOcr = (id: string) => setOcrIds((cur) => new Set(cur).add(id));
  return { states, runOcr, ocring: ocrIds };
}
