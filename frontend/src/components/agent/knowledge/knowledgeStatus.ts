import { documentCountLabel } from '@/lib/knowledge/documentCount';
import type { KnowledgeStatus } from '../tabs/KnowledgeSection';
import type { AttachableSource } from './useAttachableSources';

const docs = (n: number) => `${n} ${n === 1 ? 'document' : 'documents'}`;

/** Map the source health model to the pill + reason line shown on an agent's knowledge rows. */
export function knowledgeStatusFor(sources: AttachableSource[]): Record<string, KnowledgeStatus> {
  const out: Record<string, KnowledgeStatus> = {};
  for (const s of sources) {
    const c = s.counts;
    if (s.health === 'ready') out[s.name] = { state: 'ready', detail: documentCountLabel(c) };
    else if (s.health === 'updating') out[s.name] = { state: 'updating', detail: `${docs(c.indexed)} ready, ${c.pending} still indexing` };
    else if (s.health === 'attention') out[s.name] = { state: 'attention', detail: `${docs(c.failed)} unreadable, ${c.indexed} still searchable` };
    else if (s.health === 'broken') out[s.name] = { state: 'failed', text: 'Not working', detail: 'Search is unavailable.' };
    else if (s.health === 'paused') out[s.name] = { state: 'failed', text: 'Paused', detail: 'Turned off on the source.' };
    else if (s.health === 'empty') out[s.name] = { state: 'empty', detail: 'No documents yet.' };
  }
  return out;
}
