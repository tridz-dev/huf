const LAST_CONVERSATION_KEY = 'huf.chat.last-conversation';
const RAIL_COLLAPSED_KEY = 'huf.chat.rail.collapsed';

function read(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string | null) {
  try {
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value);
  } catch {
    // storage unavailable: the preference just will not persist
  }
}

export function readLastConversation(): string | null {
  return read(LAST_CONVERSATION_KEY) || null;
}

export function writeLastConversation(id: string | null) {
  write(LAST_CONVERSATION_KEY, id);
}

/** Forget the stored conversation only if it is the one given (so a stale id cannot wipe a newer one). */
export function clearLastConversation(id: string) {
  if (readLastConversation() === id) writeLastConversation(null);
}

export function readRailCollapsed(): boolean {
  return read(RAIL_COLLAPSED_KEY) === '1';
}

export function writeRailCollapsed(collapsed: boolean) {
  write(RAIL_COLLAPSED_KEY, collapsed ? '1' : null);
}

/**
 * Whether a bare /chat visit should jump back to the last conversation: only
 * when there is a stored id and the URL carries no explicit intent (agent,
 * project or other query), so "New chat" and agent switches stay blank.
 */
export function shouldRestoreLastConversation(
  routeChatId: string | undefined,
  search: string,
  lastId: string | null
): lastId is string {
  return !routeChatId && !search.replace(/^\?/, '') && !!lastId;
}
