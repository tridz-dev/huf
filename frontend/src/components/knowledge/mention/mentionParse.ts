/** `#source` mention helpers for the chat composer. The sent token is `#[Source name]`. */

export interface MentionTrigger { start: number; query: string }

/** A `#` at the start of a word, with no space or bracket typed after it yet. */
export function detectMention(value: string, caret: number): MentionTrigger | null {
  const before = value.slice(0, caret);
  const m = /(^|\s)#([^\s#[\]]*)$/.exec(before);
  return m ? { start: caret - m[2].length - 1, query: m[2] } : null;
}

export function insertMention(value: string, caret: number, trigger: MentionTrigger, source: string): { value: string; caret: number } {
  const token = `#[${source}] `;
  const next = value.slice(0, trigger.start) + token + value.slice(caret);
  return { value: next, caret: trigger.start + token.length };
}

export function mentionedSources(text: string): string[] {
  return Array.from(new Set(Array.from(text.matchAll(/#\[([^[\]\n]{1,140})\]/g), (m) => m[1].trim()).filter(Boolean)));
}

export function filterSources<T extends { name: string }>(sources: T[], query: string): T[] {
  const q = query.toLowerCase();
  return q ? sources.filter((s) => s.name.toLowerCase().includes(q)) : sources;
}

/** Mentioned source names the agent is not linked to (case-sensitive, as the server matches). */
export function unlinkedMentions(text: string, sources: { name: string }[]): string[] {
  const known = new Set(sources.map((s) => s.name));
  return mentionedSources(text).filter((n) => !known.has(n));
}
