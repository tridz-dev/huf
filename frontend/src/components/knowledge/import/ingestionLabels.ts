import type { IngestionItem, IngestionStatus, SourceKind } from '@/services/knowledgeApi';
import type { KnowledgeInputDoc, KnowledgeSourceDoc } from '@/types/knowledge.types';
import { HEALTH_HINT, HEALTH_LABEL, evaluateHealth } from '@/components/agent/knowledge/sourceHealth';
import { failedCountSentence, failedItemSentence } from './failedItem';
import { sentences as pythonReasonSentences } from './reasons.golden.json';

/** Plain sentences the backend already stores; re-mapping them would degrade them to a generic text. */
const STORED_REASON_SENTENCES: ReadonlySet<string> = new Set(
  Object.values(pythonReasonSentences as Record<string, string[]>).flat(),
);

export const INGESTION_STATUS_LABELS: Record<string, string> = {
  Scanning: 'Looking for files',
  Queued: 'Waiting to start',
  Running: 'Reading and indexing',
  Completed: 'Done',
  'Completed with Errors': 'Done, some files need attention',
  Failed: 'Could not finish',
  Cancelled: 'Stopped',
};

export function ingestionStatusLabel(status: IngestionStatus | string): string {
  return INGESTION_STATUS_LABELS[status] ?? status;
}

export const SOURCE_KIND_LABELS: Record<SourceKind, string> = {
  Upload: 'uploaded files',
  Zip: 'a zip file',
  Directory: 'a server folder',
  S3: 'cloud storage (S3)',
  SFTP: 'an SFTP server',
};

const SKIP_REASON_TEXT: Record<string, string> = {
  'No Text': 'No readable text was found in this file.',
  Unsupported: 'This file type is not supported.',
  Unsafe: 'Blocked for safety (unsafe path, link or encrypted file inside the zip).',
  'Too Large': 'This file is larger than the size limit.',
  Duplicate: 'Already added: this content is already in this source.',
  Damaged: 'This file looks damaged or is not a real document, so it was skipped.',
  Unchanged: 'Already added and has not changed.',
};

// Mirrors huf/ai/knowledge/library/reasons.py so file rows and library cards agree.
export const MODEL_NOT_FOUND_REASON = 'That embedding model was not found for this provider.';
const MODEL_NOT_FOUND =
  /notfounderror|model_not_found|no such model|models?\/[\w.:-]+ (is )?not found|model [^.]{0,80}(not found|does not exist|not available)|not found for api version/;
const SIZE_MISMATCH = /embedding size \((\d+)\) does not match this source \((\d+)\)/;

const ERROR_REASONS: Array<[RegExp, string]> = [
  [/401|unauthori[sz]ed|invalid api key|api key not valid|api_key_invalid|authentication/, 'Invalid API key or credentials.'],
  [/403|forbidden|permission/, 'Access was denied. Check the credentials and permissions.'],
  [/429|rate limit|too many requests|quota|resource.?exhausted/, 'Rate limited by the provider. Try again in a few minutes.'],
  [/dimension|expects \d+|assertionerror|vector size/, 'The embedding size does not match this source. Change the dimension in Settings and rebuild.'],
  [/encrypted|password.protected/, 'This file is protected with a password.'],
  [/unsupported|not supported|unknown file/, 'This file type is not supported.'],
  [/empty|no text/, 'No readable text was found in this file.'],
];

/** Plain-language reason for a raw error message (file row, readiness panel). Never raw text. */
export function errorReason(message?: string | null, noun: 'file' | 'page' = 'file'): string {
  const text = errorReasonText(message);
  return noun === 'file' ? text : text.replace(/\bfile\b/g, noun);
}

function errorReasonText(message?: string | null): string {
  if (message && STORED_REASON_SENTENCES.has(message)) return message;
  const raw = (message || '').toLowerCase();
  const sizes = SIZE_MISMATCH.exec(raw);
  if (sizes) {
    return `The embedding size (${sizes[1]}) does not match this source (${sizes[2]}). Change the dimension in Settings and rebuild.`;
  }
  if (MODEL_NOT_FOUND.test(raw)) return MODEL_NOT_FOUND_REASON;
  if (raw.includes('worker died') || raw.includes('timed out') || raw.includes('timeout')) {
    return 'Processing was interrupted. Try again.';
  }
  if (raw.includes('modified after you have opened')) {
    return 'Processing was interrupted. Try again.';
  }
  if (raw.includes('needs a sign-in')) {
    return 'This address is private. Share the Google Sheet or page publicly, then try again.';
  }
  if (raw.includes('fetch url') || raw.includes('404') || raw.includes('resolve')) {
    return 'We could not reach that address.';
  }
  for (const [pattern, reason] of ERROR_REASONS) if (pattern.test(raw)) return reason;
  return failedItemSentence('file');
}

/** True when the item came from a web address rather than a file. */
export function isPageItem(item: { external_key?: string | null; url?: string | null }): boolean {
  return !!item.url || /^https?:\/\//i.test(item.external_key ?? '');
}

/** Plain-language reason for a skipped or failed item. Never shows raw internals. */
export function itemReason(item: Pick<IngestionItem, 'status' | 'skip_reason' | 'error_message'> & { external_key?: string | null; url?: string | null }): string {
  const noun = isPageItem(item) ? 'page' : 'file';
  if (item.status === 'Skipped') {
    return (item.skip_reason && SKIP_REASON_TEXT[item.skip_reason]) || `This ${noun} was skipped.`;
  }
  if (item.status === 'Error') {
    return errorReason(item.error_message, noun);
  }
  return '';
}

export function itemStatusLabel(status: IngestionItem['status']): string {
  switch (status) {
    case 'Indexed':
      return 'Ready';
    case 'Error':
      return 'Failed';
    case 'Processing':
      return 'Indexing';
    case 'Pending':
      return 'Waiting';
    default:
      return status;
  }
}

export type HealthKey = 'ready' | 'updating' | 'attention' | 'empty' | 'broken' | 'paused';

export interface Health {
  key: HealthKey;
  label: string;
  hint: string;
}

export interface InputCounts {
  total: number;
  ready: number;
  failed: number;
  skipped: number;
  inProgress: number;
}

export function countInputs(inputs: Array<Pick<KnowledgeInputDoc, 'status'>>): InputCounts {
  const c: InputCounts = { total: inputs.length, ready: 0, failed: 0, skipped: 0, inProgress: 0 };
  for (const input of inputs) {
    const s = input.status as string;
    if (s === 'Indexed') c.ready += 1;
    else if (s === 'Error') c.failed += 1;
    else if (s === 'Skipped') c.skipped += 1;
    else c.inProgress += 1;
  }
  return c;
}

/** Same buckets as countInputs, from server-side per-status counts. */
export function countFromStatusRows(rows: Array<{ status: string; count: number }>): InputCounts {
  const c: InputCounts = { total: 0, ready: 0, failed: 0, skipped: 0, inProgress: 0 };
  for (const { status, count } of rows) {
    c.total += count;
    if (status === 'Indexed') c.ready += count;
    else if (status === 'Error') c.failed += count;
    else if (status === 'Skipped') c.skipped += count;
    else c.inProgress += count;
  }
  return c;
}

const HEALTH_HINT_OVERRIDE: Partial<Record<HealthKey, string>> = {
  broken: 'Search is unavailable. Open Settings or try Rebuild search index.',
};

/** Plain-language health model; the rules live in evaluateHealth (sourceHealth.ts). */
export function computeHealth(
  source: Pick<KnowledgeSourceDoc, 'status' | 'disabled' | 'error_message'> | null,
  counts: InputCounts,
  hasActiveIngestion: boolean,
): Health {
  const key = evaluateHealth({
    disabled: source?.disabled === 1,
    status: source?.status,
    total: counts.total,
    ready: counts.ready,
    failed: counts.failed,
    inProgress: counts.inProgress,
    activeIngestion: hasActiveIngestion,
  });
  const hint =
    key === 'attention'
      ? failedCountSentence(counts.failed)
      : HEALTH_HINT_OVERRIDE[key] ?? HEALTH_HINT[key];
  return { key, label: HEALTH_LABEL[key], hint };
}

/** Display name for an input/problem row: the file's own name, never a raw `upload://`/`zip://` key. */
export function displayFileLabel(fileName?: string | null, externalKey?: string | null): string {
  if (fileName) return fileName;
  if (!externalKey) return '';
  const path = externalKey.replace(/#[0-9a-f]{40}$/, '').replace(/^[a-z0-9]+:\/\//i, '');
  return path.split('/').filter(Boolean).pop() || externalKey;
}
