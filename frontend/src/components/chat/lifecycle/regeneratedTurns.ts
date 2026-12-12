import type { MessageType } from '../types';

/**
 * Regenerate / Retry re-sends the previous user text through the composer,
 * and the backend stores that as one more user message (it has no "re-run the
 * last turn" endpoint). The duplicate is therefore hidden in the transcript:
 * each regenerate records which occurrence of that text is the duplicate, so
 * it stays hidden after a reload too. Counted from the start of the loaded
 * transcript, which is stable as later turns are appended.
 */
const STORAGE_PREFIX = 'huf:chat:regenerated:';

export type RegeneratedTurns = Record<string, number[]>;

const normalize = (text: string | undefined) => (text ?? '').trim();

function isUserText(message: MessageType): boolean {
  return message.from === 'user' && !!normalize(message.versions[0]?.content);
}

/** Number of user messages with exactly this text; the next one sent has this index. */
export function countUserOccurrences(messages: MessageType[], text: string): number {
  const wanted = normalize(text);
  return messages.filter((m) => isUserText(m) && normalize(m.versions[0].content) === wanted).length;
}

export function markRegenerated(marks: RegeneratedTurns, text: string, occurrence: number): RegeneratedTurns {
  const key = normalize(text);
  const existing = marks[key] ?? [];
  return existing.includes(occurrence) ? marks : { ...marks, [key]: [...existing, occurrence] };
}

/** Drops the user bubbles that a regenerate / retry added. Other messages are untouched. */
export function hideRegeneratedTurns(messages: MessageType[], marks: RegeneratedTurns): MessageType[] {
  if (Object.keys(marks).length === 0) return messages;
  const seen = new Map<string, number>();
  const hidden = new Set<string>();
  for (const message of messages) {
    if (!isUserText(message)) continue;
    const key = normalize(message.versions[0].content);
    const index = seen.get(key) ?? 0;
    seen.set(key, index + 1);
    if (marks[key]?.includes(index)) hidden.add(message.key);
  }
  return hidden.size === 0 ? messages : messages.filter((m) => !hidden.has(m.key));
}

export function loadRegeneratedTurns(conversationId: string | null | undefined): RegeneratedTurns {
  if (!conversationId) return {};
  try {
    const raw = sessionStorage.getItem(STORAGE_PREFIX + conversationId);
    const parsed = raw ? JSON.parse(raw) : {};
    return parsed && typeof parsed === 'object' ? (parsed as RegeneratedTurns) : {};
  } catch {
    return {};
  }
}

export function saveRegeneratedTurns(conversationId: string | null | undefined, marks: RegeneratedTurns): void {
  if (!conversationId) return;
  try {
    sessionStorage.setItem(STORAGE_PREFIX + conversationId, JSON.stringify(marks));
  } catch {
    /* storage unavailable: the duplicate only shows again after a reload */
  }
}
