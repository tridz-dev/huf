const LAST_AGENT_KEY = 'huf.chat.last-agent';

export function readLastAgent(): string | null {
  try {
    return window.localStorage.getItem(LAST_AGENT_KEY) || null;
  } catch {
    return null;
  }
}

export function writeLastAgent(name: string | null | undefined) {
  if (!name) return;
  try {
    window.localStorage.setItem(LAST_AGENT_KEY, name);
  } catch {
    // storage unavailable: the preference just will not persist
  }
}

/**
 * Agent a bare chat opens with: the last one used, else the preferred cold-start
 * agent, else the first permitted allow_chat agent. Null when none is permitted.
 */
export function pickDefaultChatAgent(
  agents: { name: string }[],
  lastUsed: string | null,
  preferred?: string,
): string | null {
  const has = (n: string | null | undefined): n is string => !!n && agents.some((a) => a.name === n);
  if (has(lastUsed)) return lastUsed;
  if (has(preferred)) return preferred;
  return agents[0]?.name ?? null;
}
