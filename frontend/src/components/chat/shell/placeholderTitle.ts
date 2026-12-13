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
