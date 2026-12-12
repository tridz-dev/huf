import { useEffect, useState } from 'react';
import { db } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import { isDefaultConversationTitle } from '@/utils/conversationTitle';

const UNTITLED = 'Untitled Chat';
const SNIPPET_MAX = 48;

/** True for titles the server assigns before a real title exists. */
export function isPlaceholderTitle(title: string | null | undefined): boolean {
  if (!title) return true;
  return title === UNTITLED || isDefaultConversationTitle(title);
}

/** One-line, length-capped preview of a message for use as a row label. */
export function snippetFromText(text: string | null | undefined): string {
  const plain = (text ?? '')
    .replace(/<[^>]*>/g, ' ')
    .replace(/[`*_#>]+/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  if (!plain) return '';
  return plain.length > SNIPPET_MAX ? `${plain.slice(0, SNIPPET_MAX - 1).trimEnd()}…` : plain;
}

const cache = new Map<string, Promise<string>>();

async function fetchFirstUserSnippet(conversationId: string): Promise<string> {
  try {
    const rows = (await db.getDocList(doctype['Agent Message'], {
      fields: ['content', 'is_agent_message'],
      filters: [['conversation', '=', conversationId]],
      orderBy: { field: 'creation', order: 'asc' },
      limit: 4,
    })) as Array<{ content?: string; is_agent_message?: number | boolean }>;
    const first = rows.find((row) => !row.is_agent_message && snippetFromText(row.content));
    return first ? snippetFromText(first.content) : '';
  } catch {
    return '';
  }
}

/**
 * Label for a rail row: the real title when there is one, otherwise a snippet
 * of the first user message so untitled chats stay distinguishable (V4-18).
 * Returns null while the snippet is loading or when none can be found.
 */
export function usePlaceholderSnippet(conversationId: string, title: string | null | undefined): string | null {
  const needed = isPlaceholderTitle(title);
  const [snippet, setSnippet] = useState<string | null>(null);

  useEffect(() => {
    if (!needed) {
      setSnippet(null);
      return;
    }
    let cancelled = false;
    let promise = cache.get(conversationId);
    if (!promise) {
      promise = fetchFirstUserSnippet(conversationId);
      cache.set(conversationId, promise);
      // Do not remember failures/empties forever: a chat with no message yet gets one retry later.
      promise.then((value) => {
        if (!value) cache.delete(conversationId);
      });
    }
    promise.then((value) => {
      if (!cancelled) setSnippet(value || null);
    });
    return () => {
      cancelled = true;
    };
  }, [conversationId, needed]);

  return needed ? snippet : null;
}
