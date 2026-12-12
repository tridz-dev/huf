import { useEffect, useState } from 'react';
import { getConversation } from '@/services/chatApi';
import { getAgent } from '@/services/agentApi';
import { getProviderStatus } from '@/services/hubApi';
import { DEFAULT_COLD_START_AGENT } from '../useChatAgentIdentity';
import { PROVIDER_KEY_MISSING_EVENT } from './providerKey';

/**
 * Whether the agent for the open chat (or the new-chat agent) uses a provider
 * with no API key. Frontend only: it reads the existing provider status and
 * also reacts to the PROVIDER_KEY_MISSING_EVENT raised after a failed run.
 * Returns the provider name (or '' when unknown) while the key is missing.
 */
export function useProviderKeyState(chatId: string | null, agentParam: string | null): string | null {
  const [missing, setMissing] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setMissing(null);
    (async () => {
      try {
        let agentName = agentParam ?? DEFAULT_COLD_START_AGENT;
        if (chatId) {
          const conversation = await getConversation(chatId);
          if (!conversation?.agent) return;
          agentName = conversation.agent;
        }
        const agent = await getAgent(agentName);
        if (!agent?.provider) return;
        const statuses = await getProviderStatus();
        const row = statuses.find((s) => s.name === agent.provider);
        if (!cancelled && row && !row.configured) setMissing(row.provider_name || row.name);
      } catch {
        // Status is advisory; a failed lookup must never block chatting.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [chatId, agentParam]);

  useEffect(() => {
    const onMissing = (event: Event) => {
      const detail = (event as CustomEvent<{ provider?: string | null }>).detail;
      setMissing(detail?.provider ?? '');
    };
    window.addEventListener(PROVIDER_KEY_MISSING_EVENT, onMissing);
    return () => window.removeEventListener(PROVIDER_KEY_MISSING_EVENT, onMissing);
  }, []);

  return missing;
}
