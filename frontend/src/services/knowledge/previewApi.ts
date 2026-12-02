import { call, db } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import { handleFrappeError } from '@/lib/frappe-error';

const PREVIEW_API = 'huf.ai.knowledge.api.preview';

export interface PreviewChunk {
  index: number;
  text: string;
  tokens: number;
  char_start: number;
  char_end: number;
}

export interface ChunkPreview {
  no_text: boolean;
  chunks: PreviewChunk[];
  total_chunks: number;
  /** Null when more chunks exist than are shown. */
  total_tokens: number | null;
  character_count: number;
  chunk_size: number;
  chunk_overlap: number;
  source_chunk_size: number;
  source_chunk_overlap: number;
  used_ocr: boolean;
  /** Only set for a file with no text: whether an OCR model is set up. */
  ocr_available: boolean;
  truncated: boolean;
}

export interface PreviewRequest {
  knowledge_source: string;
  /** Name of an uploaded File record. */
  file?: string;
  text?: string;
  url?: string;
  chunk_size?: number;
  chunk_overlap?: number;
  use_ocr?: boolean;
}

/** Split one input the way indexing would, without writing anything. */
export async function previewChunks(req: PreviewRequest): Promise<ChunkPreview> {
  try {
    const result = (await call.post(`${PREVIEW_API}.preview_chunks`, {
      ...req,
      use_ocr: req.use_ocr ? 1 : 0,
    })) as { message?: ChunkPreview } & ChunkPreview;
    return result.message ?? result;
  } catch (error) {
    handleFrappeError(error, 'Could not preview this content');
  }
}

/** Save the chosen split as the source's setting (applies to future indexing). */
export async function applyChunkSettings(knowledgeSource: string, chunkSize: number, chunkOverlap: number) {
  try {
    await db.updateDoc(doctype['Knowledge Source'], knowledgeSource, {
      chunk_size: chunkSize,
      chunk_overlap: chunkOverlap,
    });
  } catch (error) {
    handleFrappeError(error, 'Could not save the chunk settings');
  }
}
