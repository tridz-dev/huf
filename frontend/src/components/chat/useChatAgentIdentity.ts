import { useEffect, useState, useCallback, useRef } from 'react';

import { getConversation } from '@/services/chatApi';
import { getAgent, getChatAgents } from '@/services/agentApi';
import { pickDefaultChatAgent, readLastAgent, writeLastAgent } from './shell/defaultAgent';
import type { AgentStarterPromptRow } from '@/types/agent.types';
import { publishComposerMode, useComposerMode } from './composer/composerMode';

export const DEFAULT_COLD_START_AGENT = 'Hub Orchestrator';

// Pre-populate the agent name for a new chatId so ChatInput never flashes
// invisible while `getConversation` is in-flight after a new-conversation
// navigation (ChatInput returns null when agentName is empty).
const _agentNameCache = new Map<string, string>();
export function cacheAgentNameForChat(chatId: string, agentName: string): void {
  _agentNameCache.set(chatId, agentName);
}
function consumeAgentNameCache(chatId: string): string {
  const name = _agentNameCache.get(chatId);
  if (name !== undefined) _agentNameCache.delete(chatId);
  return name ?? '';
}

/** localStorage key for cross-tab sync of the tool-execution-details toggle */
function toolDetailsKey(agent: string): string {
  return `huf:agent:${agent}:show_tool_execution_details`;
}

/** Write the setting to localStorage so other tabs can pick it up via the `storage` event. */
export function writeToolDetailsSetting(agent: string, enabled: boolean): void {
  try {
    localStorage.setItem(toolDetailsKey(agent), enabled ? '1' : '0');
  } catch {
    // Storage full or unavailable – non-critical
  }
}

export function useChatAgentIdentity(chatId: string | null, searchParams: URLSearchParams) {
  const [agentName, setAgentName] = useState<string>(() =>
    chatId
      ? consumeAgentNameCache(chatId)
      : (searchParams.get('agent') ?? DEFAULT_COLD_START_AGENT)
  );
  const [agentDisplayName, setAgentDisplayName] = useState<string>('');
  const [agentModel, setAgentModel] = useState<string | null>(null);
  const [agentColor, setAgentColor] = useState<string | null>(null);
  const [agentDescription, setAgentDescription] = useState<string>('');
  const [starterPrompts, setStarterPrompts] = useState<AgentStarterPromptRow[]>([]);
  const [showToolExecutionDetails, setShowToolExecutionDetails] = useState<boolean>(true);
  const [allowFileUpload, setAllowFileUpload] = useState<boolean>(false);
  const [maxUploadSizeMb, setMaxUploadSizeMb] = useState<number | null>(null);
  const [runImmediately, setRunImmediately] = useState<boolean>(false);
  const [autonamingOfConversationTitle, setAutonamingOfConversationTitle] = useState<boolean>(true);
  const composerMode = useComposerMode(agentName);
  const agentNameRef = useRef<string>('');

  // Keep ref in sync so async callbacks see the latest value
  agentNameRef.current = agentName;

  /** Apply the value from the API and cache it in localStorage */
  const applyToolDetails = useCallback((agent: string, value: 0 | 1 | undefined) => {
    const enabled = value === 1;
    setShowToolExecutionDetails(enabled);
    writeToolDetailsSetting(agent, enabled);
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function loadFromConversation(conversationId: string) {
      try {
        const conversation = await getConversation(conversationId);
        if (!conversation?.agent) return;

        if (!cancelled) {
          writeLastAgent(conversation.agent);
          setAgentName(conversation.agent);
        }

        try {
          const agentData = await getAgent(conversation.agent);
          if (!cancelled) {
            publishComposerMode(conversation.agent, agentData);
            setAgentDisplayName(agentData.agent_name || conversation.agent);
            setAgentModel(agentData.model || null);
            setAgentColor(agentData.agent_color || null);
            setAgentDescription(agentData.description || '');
            setStarterPrompts(agentData.starter_prompts || []);
            applyToolDetails(conversation.agent, agentData.show_tool_execution_details);
            setAllowFileUpload(agentData.allow_file_upload === 1);
            setMaxUploadSizeMb(agentData.max_upload_size_mb ?? null);
            setRunImmediately(agentData.run_immediately === 1);
            setAutonamingOfConversationTitle(agentData.autonaming_of_conversation_title !== 0);
          }
        } catch (error) {
          console.error('Failed to load agent color', error);
          if (!cancelled) {
            setAgentDisplayName('');
            setAgentModel(null);
            setAgentColor(null);
            setAgentDescription('');
            setStarterPrompts([]);
            setShowToolExecutionDetails(true);
            setAllowFileUpload(false);
            setMaxUploadSizeMb(null);
            setRunImmediately(false);
            setAutonamingOfConversationTitle(true);
          }
        }
      } catch (error) {
        console.error('Failed to load conversation agent', error);
      }
    }

    async function loadFromQueryParam() {
      let agentFromQuery = searchParams.get('agent');
      if (!agentFromQuery) {
        // Bare chat: last used agent, else the first permitted allow_chat agent (the old
        // fixed cold-start agent may not be permitted for this user).
        try {
          agentFromQuery = pickDefaultChatAgent(await getChatAgents(), readLastAgent(), DEFAULT_COLD_START_AGENT);
        } catch {
          agentFromQuery = null;
        }
        agentFromQuery = agentFromQuery ?? DEFAULT_COLD_START_AGENT;
      }
      if (cancelled) return;
      writeLastAgent(agentFromQuery);
      setAgentName(agentFromQuery);

      try {
        const agentData = await getAgent(agentFromQuery);
        if (!cancelled) {
          publishComposerMode(agentFromQuery, agentData);
          setAgentDisplayName(agentData.agent_name || agentFromQuery);
          setAgentModel(agentData.model || null);
          setAgentColor(agentData.agent_color || null);
          setAgentDescription(agentData.description || '');
          setStarterPrompts(agentData.starter_prompts || []);
          applyToolDetails(agentFromQuery, agentData.show_tool_execution_details);
          setAllowFileUpload(agentData.allow_file_upload === 1);
          setMaxUploadSizeMb(agentData.max_upload_size_mb ?? null);
          setRunImmediately(agentData.run_immediately === 1);
          setAutonamingOfConversationTitle(agentData.autonaming_of_conversation_title !== 0);
        }
      } catch (error) {
        console.error('Failed to load agent color', error);
        if (!cancelled) {
          setAgentDisplayName('');
          setAgentModel(null);
          setAgentColor(null);
          setAgentDescription('');
          setStarterPrompts([]);
          setShowToolExecutionDetails(true);
          setAllowFileUpload(false);
          setMaxUploadSizeMb(null);
          setRunImmediately(false);
          setAutonamingOfConversationTitle(true);
        }
      }
    }

    if (chatId) loadFromConversation(chatId);
    else loadFromQueryParam();

    return () => {
      cancelled = true;
    };
  }, [chatId, searchParams, applyToolDetails]);

  // ── Cross-tab sync via localStorage `storage` event ──────────────
  // Instant sync when another tab in the SAME React SPA writes to localStorage
  useEffect(() => {
    if (!agentName) return;

    const expectedKey = toolDetailsKey(agentName);

    function handleStorageChange(event: StorageEvent) {
      if (event.key !== expectedKey) return;
      if (event.newValue === '1') setShowToolExecutionDetails(true);
      else if (event.newValue === '0') setShowToolExecutionDetails(false);
    }

    window.addEventListener('storage', handleStorageChange);
    return () => window.removeEventListener('storage', handleStorageChange);
  }, [agentName]);

  // ── Re-fetch from API when tab regains focus ─────────────────────
  // Handles ALL save methods: React SPA, Frappe desk form, API/scripts
  useEffect(() => {
    if (!agentName) return;
    let cancelled = false;

    function handleVisibilityChange() {
      if (document.visibilityState !== 'visible') return;
      const currentAgent = agentNameRef.current;
      if (!currentAgent) return;

      // Re-fetch the authoritative value from the server
      getAgent(currentAgent)
        .then((agentData) => {
          if (cancelled) return;
          publishComposerMode(currentAgent, agentData);
          setAgentDisplayName(agentData.agent_name || currentAgent);
          setAgentModel(agentData.model || null);
          setAgentColor(agentData.agent_color || null);
          setAgentDescription(agentData.description || '');
          setStarterPrompts(agentData.starter_prompts || []);
          applyToolDetails(currentAgent, agentData.show_tool_execution_details);
          setAllowFileUpload(agentData.allow_file_upload === 1);
          setMaxUploadSizeMb(agentData.max_upload_size_mb ?? null);
          setRunImmediately(agentData.run_immediately === 1);
          setAutonamingOfConversationTitle(agentData.autonaming_of_conversation_title !== 0);
        })
        .catch(() => {
          // Non-critical – keep existing value
        });
    }

    document.addEventListener('visibilitychange', handleVisibilityChange);
    return () => {
      cancelled = true;
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [agentName, applyToolDetails]);

  return {
    agentName,
    agentDisplayName,
    agentModel,
    agentColor,
    agentDescription,
    starterPrompts,
    showToolExecutionDetails,
    allowFileUpload,
    maxUploadSizeMb,
    runImmediately,
    autonamingOfConversationTitle,
    composerMode,
    agentModality: composerMode === 'text' ? 'Text' : composerMode === 'voice' ? 'Voice' : 'Both',
  };
}
