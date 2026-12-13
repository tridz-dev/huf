// Unsent composer text, kept for the browser session so switching chat, agent or project does not lose it.
const PREFIX = 'huf.chat.draft:';

type Store = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

function defaultStore(): Store | null {
  try {
    return typeof sessionStorage === 'undefined' ? null : sessionStorage;
  } catch {
    return null;
  }
}

/** An existing chat keeps its own draft; a not-yet-created chat is keyed by the agent it is for. */
export function draftKey(chatId: string | null | undefined, agentName: string): string {
  return chatId ? `c:${chatId}` : `n:${agentName}`;
}

export function loadDraft(key: string, store: Store | null = defaultStore()): string {
  try {
    return store?.getItem(PREFIX + key) ?? '';
  } catch {
    return '';
  }
}

/** Empty text removes the entry, so sending (which empties the composer) clears the draft. */
export function saveDraft(key: string, text: string, store: Store | null = defaultStore()): void {
  try {
    if (!store) return;
    if (text.trim()) store.setItem(PREFIX + key, text);
    else store.removeItem(PREFIX + key);
  } catch {
    // storage blocked or full: the draft is just not kept
  }
}

export const clearDraft = (key: string, store: Store | null = defaultStore()): void => saveDraft(key, '', store);
