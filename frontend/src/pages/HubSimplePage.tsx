import { useState, useEffect, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { motion, AnimatePresence } from 'motion/react';
import { Plus, Send } from 'lucide-react';
import { usePermissions } from '@/contexts/PermissionsContext';
import { IconRailButton } from '@/components/IconRail';
import { HubConversationView } from '@/components/hub/HubConversationView';
import { AutoGrowTextarea } from '@/components/hub/AutoGrowTextarea';
import { HubRecentChats } from '@/components/hub/HubRecentChats';
import { SlashCommandMenu } from '@/components/hub/SlashCommandMenu';
import { Button } from '@/components/ui/button';
import { KnowsChips } from '@/components/knowledge/mention/KnowsChips';
import { useAgentKnows } from '@/components/knowledge/mention/useAgentKnows';
import { useAttachableSources } from '@/components/agent/knowledge/useAttachableSources';
import { isAttachable } from '@/components/agent/knowledge/sourceHealth';
import { SidebarTrigger } from '@/components/ui/sidebar';
import { getHubReadiness, HubReadiness } from '@/services/hubApi';
import { isMissingProviderKeyError, providerNameFromError } from '@/components/chat/shell/providerKey';
import { HUB_PROVIDER_KEY_SENTINEL } from '@/components/hub/hubSentinels';
import { ConnectCard } from '@/components/hufInference/ConnectCard';
import { AdvancedByokDisclosure } from '@/components/hufInference/AdvancedByokDisclosure';
import type { ToolConfirmation } from '@/services/toolConfirmation/toolConfirmationApi';
import { getRunToolResults, getStreamingToolResults } from '@/components/hub/runToolResults';
import { describeSendFailure, finishHubTurn, hubMessagesFromRows, type HubMessage } from '@/components/hub/hubTurn';
import { mergeToolResults } from '@/components/hub/hubLive';
import { useHubLiveToolResults } from '@/components/hub/useHubLiveToolResults';
import { useHubApprovals } from '@/components/hub/useHubApprovals';
import { getConversationMessages } from '@/services/chatApi';
import { sendMessage, streamingAvailable } from '@/services/streamChatApi';
import {
  isSceneryEnabled,
  getSceneryOpacity,
  SCENERY_IMAGE_URL,
} from '@/lib/personalization';

type Message = HubMessage;

interface StarterPrompt {
  label: string;
  /** Small right-aligned note, e.g. "4 sources". */
  hint?: string;
  /** Puts this text in the composer instead of sending. */
  prefill?: string;
  route?: string;
  message?: string;
}

const STARTER_PROMPTS: Record<string, StarterPrompt[]> = {
  admin: [
    { label: 'Create approval flow for ToDo', route: '/flows' },
    { label: 'Invite user and assign Builder role', route: '/members' },
    { label: 'Show weekly cost analysis', route: '/dashboard' },
    { label: 'List failed automations today', route: '/executions?status=Failed&range=today' },
  ],
  builder: [
    { label: 'Build a new flow', route: '/flows' },
    { label: 'Create a new knowledge agent', route: '/agents' },
    { label: 'Browse existing agents', route: '/agents' },
    { label: 'Add an agent tool', route: '/agents' },
  ],
  viewer: [
    { label: 'Show dashboard metrics', route: '/dashboard' },
    { label: 'List active agents', route: '/agents' },
    { label: 'View flow success rates', route: '/executions' },
    { label: 'Generate cost report', route: '/dashboard' },
  ],
};

const LAST_HUB_CONVERSATION_KEY = 'huf-hub-last-conversation';

function readLastHubConversation(): string | null {
  try {
    return window.localStorage.getItem(LAST_HUB_CONVERSATION_KEY);
  } catch {
    return null;
  }
}

function writeLastHubConversation(id: string | undefined) {
  try {
    if (id) window.localStorage.setItem(LAST_HUB_CONVERSATION_KEY, id);
    else window.localStorage.removeItem(LAST_HUB_CONVERSATION_KEY);
  } catch {
    // storage unavailable: the transcript just won't survive a reload
  }
}

/** "Ask your documents" replaces the last generic suggestion once at least one source is ready (mockup c14). */
function withDocumentsChip(prompts: StarterPrompt[], readySources: number): StarterPrompt[] {
  if (readySources === 0) return prompts;
  const chip: StarterPrompt = {
    label: 'Ask your documents',
    hint: `${readySources} ${readySources === 1 ? 'source' : 'sources'}`,
    prefill: 'Search my documents for ',
  };
  return [...prompts.slice(0, -1), chip];
}

export default function HubSimplePage() {
  const navigate = useNavigate();
  const { hufRole } = usePermissions();

  const role =
    hufRole === 'Huf Admin' ? 'admin'
    : hufRole === 'Huf Manager' || hufRole === 'Huf User' ? 'builder'
    : 'viewer';

  const [messages, setMessages] = useState<Message[]>([]);
  const [inputValue, setInputValue] = useState('');
  const [showSlashMenu, setShowSlashMenu] = useState(false);
  const [slashQuery, setSlashQuery] = useState('');
  const [isInputFocused, setIsInputFocused] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const hubKnows = useAgentKnows('Hub Orchestrator');
  const { sources: knowledgeSources } = useAttachableSources(true);
  const readySources = knowledgeSources.filter((x) => isAttachable(x.health)).length;

  const [hasProvider, setHasProvider] = useState<boolean | null>(null);
  const [readiness, setReadiness] = useState<HubReadiness | null>(null);
  // Resolves once readiness is known, so a message sent before that waits instead of claiming no provider.
  const readinessLoad = useRef<Promise<boolean> | null>(null);
  const streamingKey = useRef<string | null>(null);
  const seenRun = useRef<{ runId: string | null }>({ runId: null });
  const [confirmations, setConfirmations] = useState<Record<string, ToolConfirmation>>({});
  const [conversationId, setConversationId] = useState<string | undefined>(undefined);
  const [isStreaming, setIsStreaming] = useState(false);
  const reloadSaved = useCallback(async (id: string) => {
    const res = await getConversationMessages({ conversation: id, limit: 100 });
    setMessages(hubMessagesFromRows(res?.data ?? []));
  }, []);
  const fetchSavedContents = useCallback(async (id: string) => {
    const res = await getConversationMessages({ conversation: id, limit: 100 });
    return (res?.data ?? []).map((r) => r.content);
  }, []);
  const approvals = useHubApprovals({ conversationId, setConfirmations, fetchContents: fetchSavedContents, reload: reloadSaved });
  const live = useHubLiveToolResults(conversationId, streamingKey, setMessages, approvals.onApproval);
  const [scenery, setScenery] = useState(false);
  const [sceneryOpacity, setSceneryOpacity] = useState(100);

  // Load scenery preference from localStorage on mount and on cross-tab changes
  useEffect(() => {
    const update = () => {
      setScenery(isSceneryEnabled());
      setSceneryOpacity(getSceneryOpacity());
    };
    update();
    window.addEventListener('storage', update);
    return () => window.removeEventListener('storage', update);
  }, []);

  // Keep the open Hub conversation across reloads; restore it on mount.
  const restoreIdRef = useRef<string | null>(readLastHubConversation());
  useEffect(() => {
    if (conversationId) writeLastHubConversation(conversationId);
  }, [conversationId]);

  useEffect(() => {
    const last = restoreIdRef.current;
    if (!last) return;
    handleLoadConversation(last).catch(() => writeLastHubConversation(undefined));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Detect slash commands
  useEffect(() => {
    const lastSlash = inputValue.lastIndexOf('/');
    if (lastSlash !== -1) {
      const after = inputValue.slice(lastSlash + 1);
      if (!after.includes(' ')) {
        setSlashQuery(after);
        setShowSlashMenu(true);
        return;
      }
    }
    setShowSlashMenu(false);
  }, [inputValue]);

  // Check hub readiness on mount
  useEffect(() => {
    readinessLoad.current = getHubReadiness().then(result => {
      setReadiness(result);
      setHasProvider(result.ready);
      return result.ready;
    }).catch(() => {
      setHasProvider(false);
      return false;
    });
  }, []);

  // While a turn streams, surface its saved tool results (an approval card must show before the run ends).
  useEffect(() => {
    if (!isStreaming) return;
    let stopped = false;
    const poll = async () => {
      const key = streamingKey.current;
      const toolResults = key ? await getStreamingToolResults(seenRun.current).catch(() => []) : [];
      if (stopped || !toolResults.length) return;
      setMessages(prev => prev.map((m) => (m._key === key ? { ...m, toolResults: mergeToolResults(m.toolResults, toolResults) } : m)));
    };
    const timer = setInterval(poll, 2000);
    return () => { stopped = true; clearInterval(timer); };
  }, [isStreaming]);

  const sendToAgent = async (msg: string) => {
    const ready = hasProvider ?? await (readinessLoad.current ?? Promise.resolve(false));
    if (!ready) {
      setTimeout(() => {
        setMessages(prev => [...prev, { role: 'assistant', content: '__NO_PROVIDER__' }]);
      }, 300);
      return;
    }

    // Optimistically insert empty assistant message — same pattern as ChatInput
    const assistantKey = `assistant-${Date.now()}`;
    setMessages(prev => [...prev, { role: 'assistant', content: '', _key: assistantKey }]);
    streamingKey.current = assistantKey;
    seenRun.current = { runId: null };
    live.startTurn();
    setIsStreaming(true);

    // A missing provider key can arrive as streamed/returned text or as a thrown error;
    // either way it becomes the actionable key notice, never the raw credential message.
    const updateAssistantContent = (content: string) => {
      const next = isMissingProviderKeyError(content)
        ? `${HUB_PROVIDER_KEY_SENTINEL}${providerNameFromError(content) ?? ''}`
        : content;
      setMessages(prev => prev.map((m) =>
        m._key === assistantKey ? { ...m, content: next } : m
      ));
    };

    try {
      const useStream = streamingAvailable;
      const result = await sendMessage(
        { agent: 'Hub Orchestrator', message: msg, conversationId },
        { useStreaming: useStream, onDelta: useStream ? updateAssistantContent : undefined, onRunStarted: (info) => { seenRun.current.runId = info.runId ?? seenRun.current.runId; live.onRunStarted(info); } }
      );
      const message = result.message as {
        response?: string;
        conversation_id?: string;
        run?: { response?: string; conversation_id?: string };
      };
      const responseText: string =
        message.run?.response ?? message.response ?? "I've processed your request.";
      const newConvId: string =
        message.run?.conversation_id ?? message.conversation_id ?? '';
      if (!useStream) updateAssistantContent(responseText);
      setConversationId(newConvId || undefined);
      // The run id the stream announced is the fallback when the final frame does not repeat it.
      const runId = (message as { agent_run_id?: string; run?: { agent_run_id?: string } }).run?.agent_run_id
        ?? (message as { agent_run_id?: string }).agent_run_id
        ?? (seenRun.current.runId || undefined);
      // Flow-builder results (diff, validation, approval) arrive as saved tool results, not in the reply text.
      // The typing indicator ends first so the extra fetch cannot keep it on screen.
      await finishHubTurn(runId, {
        endStreaming: () => setIsStreaming(false),
        loadToolResults: getRunToolResults,
        showToolResults: (toolResults) => setMessages(prev => prev.map((m) => (m._key === assistantKey ? { ...m, toolResults: mergeToolResults(m.toolResults, toolResults) } : m))),
      });
    } catch (error) {
      updateAssistantContent(
        isMissingProviderKeyError(error) ? (error as Error).message : describeSendFailure(error, readiness),
      );
    } finally {
      setIsStreaming(false);
    }
  };

  const handleSend = () => {
    if (!inputValue.trim()) return;
    const msg = inputValue.trim();
    setInputValue('');
    setShowSlashMenu(false);
    setMessages(prev => [...prev, { role: 'user', content: msg }]);
    sendToAgent(msg);
  };

  // Send an explicit string (e.g. an ask-user card answer) without touching the input state
  const sendText = (text: string) => {
    setMessages(prev => [...prev, { role: 'user', content: text }]);
    sendToAgent(text);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey && !showSlashMenu) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleSlashSelect = (cmd: string) => {
    const routeMap: Record<string, string> = {
      '/flow': '/flows', '/agent': '/agents', '/users': '/members',
      '/runs': '/executions', '/knowledge': '/knowledge', '/settings': '/models', '/cost': '/dashboard',
    };
    const lastSlash = inputValue.lastIndexOf('/');
    setInputValue(inputValue.slice(0, lastSlash) + cmd + ' ');
    setShowSlashMenu(false);
    textareaRef.current?.focus();
    // Navigate if it's a pure command (nothing before slash)
    if (lastSlash === 0 || lastSlash === -1) {
      const route = routeMap[cmd];
      if (route) { navigate(route); return; }
    }
  };

  const handlePromptClick = (prompt: StarterPrompt) => {
    if (prompt.prefill) {
      setInputValue(prompt.prefill);
      textareaRef.current?.focus();
      return;
    }
    if (prompt.route) {
      navigate(prompt.route);
      return;
    }
    const msg = prompt.message || prompt.label;
    setMessages([{ role: 'user', content: msg }]);
    sendToAgent(msg);
  };

  const handleNewChat = () => {
    writeLastHubConversation(undefined);
    setMessages([]);
    setInputValue('');
    setShowSlashMenu(false);
    setConversationId(undefined);
  };

  // Leave the conversation view back to the hub greeting without destroying
  // the conversation — conversationId is preserved so the chat stays
  // resumable via the HubRecentChats flyout.
  const handleGoHome = () => {
    writeLastHubConversation(undefined);
    setMessages([]);
    setInputValue('');
    setShowSlashMenu(false);
    setSlashQuery('');
  };

  // Resume a previous Hub Orchestrator conversation picked from HubRecentChats
  const handleLoadConversation = async (id: string) => {
    const res = await getConversationMessages({ conversation: id, limit: 100 });
    setMessages(hubMessagesFromRows(res?.data ?? []));
    setConversationId(id);
  };

  return (
    <div className="h-full flex bg-paper overflow-hidden relative">
      {scenery && (
        <div
          aria-hidden="true"
          className="absolute inset-0 z-0"
          style={{
            backgroundImage: `url(${SCENERY_IMAGE_URL})`,
            backgroundSize: 'cover',
            backgroundPosition: 'center',
            backgroundRepeat: 'no-repeat',
            opacity: sceneryOpacity / 100,
          }}
        />
      )}
      {/* Main Content — sidebar, header and user avatar are provided by
          UnifiedLayout/AppSidebar so the Hub matches the rest of the app. */}
      <div className="relative z-10 flex-1 flex flex-col h-full overflow-hidden">
        {/* Chat toolbar — new chat / resume a recent conversation */}
        <div className="absolute top-3 left-4 z-10 flex items-center gap-1">
          <SidebarTrigger className="text-steel hover:text-ink" />
          <IconRailButton icon={Plus} label="New chat" onClick={handleNewChat} />
          <HubRecentChats onSelect={handleLoadConversation} />
        </div>

        <AnimatePresence mode="wait">
          {messages.length === 0 ? (
            <motion.div
              key="home"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0, y: 24 }}
              transition={{ duration: 0.2 }}
              className="flex-1 flex flex-col"
            >
              {/* Composer stays centered — focusing must not move it */}
              <div className="absolute inset-x-0 bottom-0 top-0 flex flex-col items-center justify-center px-4">
                {/* Greeting */}
                <div className="mb-8">
                  <h1 className="font-display font-bold text-2xl tracking-wide text-ink text-center">
                    What can huf do for you today?
                  </h1>
                </div>

                {hasProvider === false && (
                  <div className="mb-4 w-full max-w-2xl">
                    <ConnectCard variant="hero" onConnected={() => setHasProvider(true)} />
                    <AdvancedByokDisclosure>
                      <Button variant="outline" size="sm" onClick={() => navigate('/providers')}>
                        Add a provider with your own key
                      </Button>
                    </AdvancedByokDisclosure>
                  </div>
                )}

                {hubKnows.length > 0 && <div className="mb-3 w-full max-w-2xl"><KnowsChips sources={hubKnows} /></div>}

                {/* Input composer */}
                <div className="w-full max-w-2xl">
                  <div className={`relative bg-panel border transition-all duration-200 ${
                    isInputFocused ? 'rounded-xl border-signal' : 'rounded-xl border-line hover:border-steel-soft'
                  }`}>
                    <AutoGrowTextarea
                      ref={textareaRef}
                      value={inputValue}
                      onChange={e => setInputValue(e.target.value)}
                      onKeyDown={handleKeyDown}
                      onFocus={() => setIsInputFocused(true)}
                      onBlur={() => setTimeout(() => setIsInputFocused(false), 150)}
                      placeholder="Ask anything or type / for commands..."
                      className="w-full px-4 py-3 pr-12 text-sm resize-none outline-none bg-transparent text-ink placeholder:text-steel-soft min-h-[52px]"
                    />
                    <Button
                      onClick={handleSend}
                      disabled={!inputValue.trim()}
                      variant="ghost"
                      size="icon-sm"
                      aria-label="Send message"
                      className="absolute right-3 bottom-3 rounded-md bg-ink text-paper disabled:bg-paper-deep disabled:text-steel-soft hover:bg-signal hover:text-paper"
                    >
                      <Send className="w-3.5 h-3.5" />
                    </Button>
                    <SlashCommandMenu isVisible={showSlashMenu} query={slashQuery} onSelect={handleSlashSelect} />
                  </div>

                  {/* Starter prompts */}
                  <motion.div
                    animate={{ opacity: showSlashMenu ? 0 : 1 }}
                    transition={{ duration: 0.15 }}
                    className={`mt-5 grid grid-cols-2 gap-2 ${showSlashMenu ? 'pointer-events-none' : ''}`}
                  >
                    {withDocumentsChip(STARTER_PROMPTS[role] || STARTER_PROMPTS.admin, readySources).map((prompt, i) => (
                      <motion.button
                        key={prompt.label}
                        initial={{ opacity: 0, y: 4 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={{ delay: 0.05 + i * 0.05 }}
                        onClick={() => handlePromptClick(prompt)}
                        className={`p-3 text-left rounded-lg border transition-all group ${prompt.prefill ? 'border-signal/40 bg-signal/5 hover:border-signal' : 'border-line hover:border-steel-soft hover:bg-paper-deep'}`}
                      >
                        <p className="flex items-center justify-between gap-2 text-xs text-steel group-hover:text-ink transition-colors line-clamp-2">
                          <span>{prompt.label}</span>
                          {prompt.hint && <span className="shrink-0 text-micro text-steel-soft">{prompt.hint}</span>}
                        </p>
                      </motion.button>
                    ))}
                  </motion.div>
                </div>
              </div>
            </motion.div>
          ) : (
            <motion.div
              key="conversation"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.2 }}
              className="flex-1 flex flex-col min-h-0 pt-10"
            >
              <HubConversationView
                messages={messages}
                inputValue={inputValue}
                setInputValue={setInputValue}
                onSend={handleSend}
                showSlashMenu={showSlashMenu}
                slashQuery={slashQuery}
                onSlashSelect={handleSlashSelect}
                onNewChat={handleNewChat}
                onHome={handleGoHome}
                onSendText={sendText}
                isStreaming={isStreaming}
                remediation={readiness?.remediation}
                confirmations={confirmations}
                onConfirmationUpdated={(c) => setConfirmations((prev) => ({ ...prev, [c.id]: c }))}
                onConfirmationDecided={(c) => { void approvals.onDecided(c); }}
              />
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}
