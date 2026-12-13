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

/** Cold-start preference when the user has no last-used agent. */
export const PREFERRED_COLD_START_AGENT = 'Hub Orchestrator';

let inflight: { at: number; promise: Promise<string | null> } | null = null;

/**
 * The single source of truth for "which agent does a bare new chat use". The
 * header, welcome card, composer and provider-key banner all resolve through
 * this (one permitted-agents fetch shared for a few seconds), so they cannot
 * disagree. `listAgents` is injected to keep this module free of API imports.
 * Resolves null when the user may not chat with any agent; on a failed list
 * call it falls back to the last used / preferred name rather than blocking.
 */
export function resolveDefaultChatAgent(
  listAgents: () => Promise<{ name: string }[]>,
  now: () => number = Date.now,
): Promise<string | null> {
  if (inflight && now() - inflight.at < 3000) return inflight.promise;
  const promise = listAgents().then(
    (agents) => pickDefaultChatAgent(agents, readLastAgent(), PREFERRED_COLD_START_AGENT),
    () => readLastAgent() ?? PREFERRED_COLD_START_AGENT,
  );
  inflight = { at: now(), promise };
  return promise;
}

export function resetDefaultChatAgentCache() {
  inflight = null;
}
