import { useEffect, useLayoutEffect, useState, useCallback, useRef, useMemo } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { getConversationMessages, createAgentRunFeedback, getConversation, hostFromConversation, type ChatMessage } from "@/services/chatApi";
import { ArrowDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { ErrorState } from '@/components/ui/resource-state';
import { Skeleton } from '@/components/ui/skeleton';

import { useInfiniteScroll } from "@/hooks/useInfiniteScroll";
import { useChatSocket, type ToolCallEvent, type NewAgentMessageEvent, type AgentRunStatusEvent, type ConversationTitleUpdatedEvent } from '@/hooks/useChatSocket';
import { resetClientToolCallTracking } from '@/lib/clientToolDispatcher';
import { ChatMessage as ChatMessageComponent, RunningLine } from './ChatMessage';
import { OlderMessagesRetry } from '../chat-recovery/OlderMessagesRetry';
import { PendingConfirmationCards } from './confirmation/PendingConfirmationCards';
import { useFrontendToolCall } from './realtime/useFrontendToolCall';
import { useToolConfirmations } from './confirmation/useToolConfirmations';
import { extractConfirmationOutcomes, resolveConfirmations } from './confirmation/confirmationHistory';
import { ChatInput, type ChatInputHandle } from './ChatInput';
import { ColdStartHero, StarterPromptGrid } from './EmptyChatState';
import { OutputsCard } from './OutputsCard';
import type { ArtifactPaneTarget } from './useArtifactPane';
import type { ArtifactListItem } from '@/services/artifactPanelApi';
import type { MessageType } from './types';
import type { LoadingType } from './ChatInput';
import { useChatAgentIdentity } from './useChatAgentIdentity';
import { useChatScrollToBottom } from './useChatScrollToBottom';
import { useRunStatusPolling } from './useRunStatusPolling';
import { usePendingRunHydration } from './usePendingRunHydration';
import { findPendingRunId } from './composer/activeRun';
import { submitWithStoreRetry } from './feedbackRetry';
import { lastUserText } from './composer/inputGuards';
import { dropSupersededMarkers, isLastUserTurn } from './regenerateTurn';
import { useCancelledRuns } from './composer/cancelledRuns';
import { useFailedRuns } from './failedRuns';
import {
    countUserOccurrences,
    hideRegeneratedTurns,
    loadRegeneratedTurns,
    markRegenerated,
    saveRegeneratedTurns,
    type RegeneratedTurns,
} from './regeneratedTurns';
import {
    dispatchConversationTitleUpdated,
    useConversationTitlePostSuccessFallback,
} from './useConversationTitleFallback';
import {
    filterMessagesForConversation,
    groupTurnRows,
    hasStaleConversationItems,
    mergeConversationItemsIntoMessages,
    upsertAgentMessageFromSocket,
    upsertAgentRunStatusFromSocket,
    upsertToolUpdateFromSocket,
} from './chatMessageList.mappers';

/** Placeholder rows while history loads; announced to assistive tech as a status. */
function MessagesSkeleton() {
    return (
        <div role="status" aria-live="polite" aria-label="Loading messages" className="flex flex-col gap-6 py-6" data-testid="messages-skeleton">
            <span className="sr-only">Loading messages</span>
            <Skeleton className="ml-auto h-9 w-2/5" />
            <div className="flex flex-col gap-2">
                <Skeleton className="h-4 w-4/5" />
                <Skeleton className="h-4 w-3/5" />
                <Skeleton className="h-4 w-2/5" />
            </div>
            <Skeleton className="ml-auto h-9 w-1/3" />
            <div className="flex flex-col gap-2">
                <Skeleton className="h-4 w-3/4" />
                <Skeleton className="h-4 w-1/2" />
            </div>
        </div>
    );
}

interface ChatMessageListProps {
    chatId?: string | null;
    onConversationCreated?: (conversationId: string, agentName?: string) => void;
    /** Conversation artifacts, fetched once by ChatPageV2's shared
     * `useConversationArtifacts` and passed down for the end-of-transcript
     * Outputs card (spec section 28.2) — not re-fetched here. */
    artifacts?: ArtifactListItem[];
    onOpenArtifact?: (target: ArtifactPaneTarget) => void;
    activeArtifactName?: string;
    /** Whether the artifact pane is open (spec 28.2 — ARTIFACT OPEN). The
     * centre column tightens its padding/turn-gap and ChatInput collapses to
     * a single-line composer when this is true. Sourced from ChatPageV2's
     * `useArtifactPane`, threaded down through ChatWindowV2 — not
     * re-derived here. */
    artifactPaneOpen?: boolean;
}

export function ChatMessageList({
    chatId: chatIdProp,
    onConversationCreated,
    artifacts,
    onOpenArtifact,
    activeArtifactName,
    artifactPaneOpen,
}: ChatMessageListProps) {
    const { chatId: routeChatId } = useParams<{ chatId?: string }>();
    const [searchParams] = useSearchParams();
    const chatId = chatIdProp ?? (routeChatId && routeChatId !== 'new' ? routeChatId : null);
    const isNewChat = !chatId;
    // HUF Project a not-yet-created conversation should be created into.
    // Only meaningful before the first message - once `chatId` exists the
    // conversation's own `project` is authoritative (see ChatWindowHeader).
    const newConversationProject = isNewChat ? searchParams.get('project') : null;

    const [messages, setMessages] = useState<MessageType[]>([]);
    const [status, setStatus] = useState<'submitted' | 'streaming' | 'ready' | 'error'>('ready');
    const [loadingType, setLoadingType] = useState<LoadingType>('default');
    const isCreatingConversationRef = useRef(false);
    const newlyCreatedConversationIdRef = useRef<string | null>(null);
    const chatInputRef = useRef<ChatInputHandle>(null);
    const [isTransitioningToNewConversation, setIsTransitioningToNewConversation] = useState(false);
    const [conversationTitle, setConversationTitle] = useState<string | null>(null);
    const [runSucceeded, setRunSucceeded] = useState(false);
    // Device id when this conversation is hosted on a desktop (ChatInput uses it to keep such
    // turns on the request/response path).
    const [hostedDeviceId, setHostedDeviceId] = useState<string | null>(null);

    const {
        agentName,
        agentDisplayName,
        agentModel,
        agentDescription,
        agentColor,
        starterPrompts,
        showToolExecutionDetails,
        allowFileUpload,
        maxUploadSizeMb,
        runImmediately,
        autonamingOfConversationTitle,
    } = useChatAgentIdentity(chatId, searchParams);


    useEffect(() => {
        if (!chatId) {
            setConversationTitle(null);
            setRunSucceeded(false);
            setHostedDeviceId(null);
            return;
        }

        let cancelled = false;

        getConversation(chatId)
            .then((conversation) => {
                if (!cancelled) {
                    setConversationTitle(conversation?.title ?? null);
                    setHostedDeviceId(conversation ? (hostFromConversation(conversation)?.deviceId ?? null) : null);
                }
            })
            .catch(() => {
                if (!cancelled) {
                    setConversationTitle(null);
                    setHostedDeviceId(null);
                }
            });

        return () => {
            cancelled = true;
        };
    }, [chatId]);

    // Memoize initialParams to ensure stable reference but detect chatId changes
    const initialParams = useMemo(() => {
        return chatId ? { conversation: chatId } : {};
    }, [chatId]);

    // Don't fetch messages if we're transitioning to a newly created conversation
    // Use state-based check for reliable reactivity
    const shouldFetchMessages = useMemo(() => {
        return Boolean(chatId) && !isTransitioningToNewConversation;
    }, [chatId, isTransitioningToNewConversation]);

    // Enable fetching after transition period (when ref is cleared)
    useEffect(() => {
        if (chatId && newlyCreatedConversationIdRef.current === chatId) {
            // We're transitioning to a newly created conversation
            setIsTransitioningToNewConversation(true);
            
            // Enable fetching after a delay to allow navigation to complete
            // Use a longer delay to ensure messages are already displayed
            const timeoutId = setTimeout(() => {
                setIsTransitioningToNewConversation(false);
            }, 800);
            
            return () => clearTimeout(timeoutId);
        } else if (chatId && newlyCreatedConversationIdRef.current !== chatId) {
            // Not transitioning to new conversation, ensure fetching is enabled
            setIsTransitioningToNewConversation(false);
        }
    }, [chatId]);

    // Fetch messages
    const {
        items: conversationItems,
        initialLoading,
        loadingMore,
        hasMore,
        sentinelRef,
        error: messagesError,
        appendItems: appendConversationItems,
        reset,
        loadMore,
    } = useInfiniteScroll<
        { limit?: number; start?: number },
        ChatMessage
    >({
        fetchFn: async (params) => {
            if (!chatId) {
                return { data: [], hasMore: false };
            }
            const response = await getConversationMessages({
                conversation: chatId,
                limit: params.limit || 20,
                start: params.start || 0,
            });
            return {
                data: response.data,
                hasMore: response.hasMore,
            };
        },
        initialParams,
        pageSize: 20,
        direction: 'reverse',
        enabled: shouldFetchMessages,
        autoLoad: shouldFetchMessages,
        autoLoadMore: shouldFetchMessages,
    });

    // Handle tool updates from socket
    const handleToolUpdate = useCallback((event: ToolCallEvent) => {
        if (event.conversation_id !== chatId) return;
        setMessages((prev) => upsertToolUpdateFromSocket(prev, event));
    }, [chatId]);

    // Handle new agent message events (e.g., Image messages)
    const handleNewMessage = useCallback((event: NewAgentMessageEvent) => {
        if (event.conversation_id !== chatId) return;
        setMessages((prev) => upsertAgentMessageFromSocket(prev, event));
    }, [chatId]);

    // Handle queued agent run lifecycle events
    const handleAgentRunStatus = useCallback((event: AgentRunStatusEvent) => {
        if (event.conversation_id !== chatId) return;
        if (event.status === 'Success') {
            setRunSucceeded(true);
        }
        setMessages((prev) => upsertAgentRunStatusFromSocket(prev, event));
    }, [chatId]);

    const handleConversationTitleUpdated = useCallback((event: ConversationTitleUpdatedEvent) => {
        if (event.conversation_id !== chatId) return;
        setConversationTitle(event.title);
        setRunSucceeded(false);
        dispatchConversationTitleUpdated({
            conversationId: event.conversation_id,
            title: event.title,
            animate: true,
        });
    }, [chatId]);

    // Socket events are best-effort/at-least-once, and the same call can
    // also arrive via the send-message HTTP response (see ChatInput), so
    // de-duplication is shared across both channels in clientToolDispatcher.
    // Clear tracked ids whenever the active conversation changes.
    useEffect(() => {
        resetClientToolCallTracking();
    }, [chatId]);

    const handleFrontendToolCall = useFrontendToolCall(chatId ?? undefined);

    const { confirmations, confirmationResolutions, upsertConfirmation, handleApproval, handleConfirmationDecided } = useToolConfirmations(chatId ?? undefined, appendConversationItems, messages);

    useChatSocket({
        conversationId: chatId,
        onApproval: handleApproval,
        onToolUpdate: handleToolUpdate,
        onNewMessage: handleNewMessage,
        onAgentRunStatus: handleAgentRunStatus,
        onConversationTitleUpdated: handleConversationTitleUpdated,
        onFrontendToolCall: handleFrontendToolCall,
    });

    useConversationTitlePostSuccessFallback({
        conversationId: chatId,
        currentTitle: conversationTitle,
        autonamingEnabled: autonamingOfConversationTitle,
        runSucceeded,
    });

    // Polling fallback: a missed socket event would otherwise leave pending
    // bubbles stuck on Queued/Started forever.
    const { stalledRuns, checkStatus } = useRunStatusPolling(messages, setMessages, chatId);

    const previousChatIdRef = useRef<string | null>(chatId);

    // Clear message state before merge/hydration when switching conversations.
    useLayoutEffect(() => {
        if (!chatId) {
            previousChatIdRef.current = chatId;
            return;
        }

        if (chatId === previousChatIdRef.current) {
            return;
        }

        const isNewConversationTransition = chatId === newlyCreatedConversationIdRef.current;
        if (!isNewConversationTransition) {
            setMessages([]);
            setIsTransitioningToNewConversation(false);
        }

        previousChatIdRef.current = chatId;
    }, [chatId]);

    const conversationItemsForChat = useMemo(
        () => (chatId ? filterMessagesForConversation(conversationItems, chatId) : []),
        [chatId, conversationItems]
    );

    // Transform conversationItems to MessageType and merge with socket messages
    useEffect(() => {
        if (!chatId) {
            if (!isCreatingConversationRef.current) {
                setMessages([]);
            }
            return;
        }

        if (isCreatingConversationRef.current) {
            return;
        }

        if (hasStaleConversationItems(conversationItems, chatId)) {
            return;
        }

        // During transition to new conversation, preserve existing messages
        // Only merge when we have actual API data
        if (isTransitioningToNewConversation) {
            // If we have conversationItems, merge them; otherwise preserve existing messages
            if (conversationItemsForChat.length > 0) {
                setMessages((prev) => mergeConversationItemsIntoMessages(prev, conversationItemsForChat, true));
            }
            // If conversationItems is empty, keep existing messages (don't clear)
            return;
        }

        // Normal merge for existing conversations
        setMessages((prev) => mergeConversationItemsIntoMessages(prev, conversationItemsForChat, false));
    }, [chatId, conversationItems, conversationItemsForChat, isTransitioningToNewConversation]);

    // Hydrate open Agent Runs after persisted messages are merged (reload / chat switch).
    usePendingRunHydration({
        chatId,
        conversationItems,
        initialLoading,
        setMessages,
    });

    // Finish new-conversation transition bookkeeping
    useEffect(() => {
        if (chatId && chatId === newlyCreatedConversationIdRef.current) {
            const timeoutId = setTimeout(() => {
                newlyCreatedConversationIdRef.current = null;
                setIsTransitioningToNewConversation(false);
            }, 1000);

            return () => clearTimeout(timeoutId);
        }
    }, [chatId]);

    const withRunMarkers = useFailedRuns(
        chatId,
        conversationItemsForChat,
        useCancelledRuns(chatId, conversationItemsForChat, messages, hasMore)
    );
    // A regenerate leaves the earlier attempt's failed/stopped marker behind in the run records.
    const allShownMessages = useMemo(() => dropSupersededMarkers(withRunMarkers), [withRunMarkers]);

    // Rows saved by older versions: Retry/Regenerate sent the user text again and the backend
    // stored another user message. Those duplicates stay out of the transcript (live and after reload).
    const [regenerated, setRegenerated] = useState<RegeneratedTurns>(() => loadRegeneratedTurns(chatId));
    useEffect(() => {
        setRegenerated(loadRegeneratedTurns(chatId));
    }, [chatId]);
    const regeneratedHidden = useMemo(
        () => hideRegeneratedTurns(allShownMessages, regenerated),
        [allShownMessages, regenerated]
    );
    // The `confirmation_result` follow-ups are bookkeeping for the model, not chat messages:
    // they leave the transcript and decide the state of their approval card (live and after reload).
    const { messages: shownMessages, outcomes: confirmationOutcomes } = useMemo(
        () => extractConfirmationOutcomes(regeneratedHidden),
        [regeneratedHidden]
    );
    const resolvedConfirmations = useMemo(
        () => resolveConfirmations(shownMessages, confirmationOutcomes, confirmations),
        [shownMessages, confirmationOutcomes, confirmations]
    );

    const { scrollContainerRef, scrollToBottomAfterPaint, showJumpToBottom, jumpToBottom } = useChatScrollToBottom({
        chatId,
        initialLoading,
        messages: shownMessages,
    });

    const handleFeedback = useCallback(
        async (
            feedbackType: 'Thumbs Up' | 'Thumbs Down',
            options?: { agentMessageId?: string; comments?: string }
        ): Promise<boolean> => {
            if (!agentName) {
                toast.error('Select an agent before submitting feedback');
                return false;
            }

            try {
                await submitWithStoreRetry(() =>
                    createAgentRunFeedback({
                        agent: agentName,
                        feedback: feedbackType,
                        comments: options?.comments,
                        conversation: chatId ?? undefined,
                        agent_message: options?.agentMessageId,
                    }),
                );
                toast.success('Thanks for the feedback!');
                return true;
            } catch (error) {
                console.error(error);
                toast.error('Could not send feedback. Please try again.');
                return false;
            }
        },
        [agentName, chatId]
    );

    // Regenerate/retry of the latest turn re-runs the stored user message on the server (no new
    // user message). An older turn cannot be re-run that way, so it is sent again as a new turn
    // and its duplicate bubble is recorded and hidden (see regeneratedTurns.ts).
    const allShownRef = useRef(allShownMessages);
    allShownRef.current = allShownMessages;
    const handleRegenerate = useCallback((userContent: string) => {
        if (chatId && isLastUserTurn(allShownRef.current, userContent)) {
            void chatInputRef.current?.send(userContent, { regenerate: true });
            return;
        }
        const occurrence = countUserOccurrences(allShownRef.current, userContent);
        setRegenerated((prev) => {
            const next = markRegenerated(prev, userContent, occurrence);
            saveRegeneratedTurns(chatId, next);
            return next;
        });
        chatInputRef.current?.send(userContent);
    }, [chatId]);

    // The latest finished answer keeps its action row visible (others reveal on hover/focus).
    const lastAnswerIndex = (() => {
        for (let i = shownMessages.length - 1; i >= 0; i--) {
            const m = shownMessages[i];
            if (m.from === 'assistant' && m.kind !== 'Tool Result' && !m.error && !!m.versions[0]?.content?.trim()) return i;
            if (m.from === 'user') return -1;
        }
        return -1;
    })();

    // Don't show loading state if we already have messages (e.g., during transition)
    const shouldShowLoading = initialLoading && shownMessages.length === 0;
    const isColdStart = isNewChat && shownMessages.length === 0;
    return (
        <div className="flex-1 flex flex-col overflow-hidden min-h-0">
            <div className="relative flex min-h-0 flex-1 flex-col">
            <OlderMessagesRetry
                error={messagesError}
                chatId={chatId}
                canRetry={!!messagesError && hasMore && !initialLoading && shownMessages.length > 0}
                loading={loadingMore}
                onRetry={() => { void loadMore(); }}
            />
            <div
                className="flex-1 overflow-y-auto min-h-0 focus-visible:outline-none"
                ref={scrollContainerRef}
                role="log"
                aria-label="Conversation"
                aria-live="off"
                tabIndex={0}
            >
                <div className={cn(
                    "flex justify-center",
                    artifactPaneOpen ? "py-[18px]" : (isColdStart ? "py-7" : "py-5")
                )}>
                <div className={cn(
                    "w-full max-w-chat-wide",
                    artifactPaneOpen ? "px-[22px]" : "px-[26px]",
                    isColdStart && "flex flex-col"
                )}>
                    {shouldShowLoading ? (
                        <MessagesSkeleton />
                    ) : messagesError && !initialLoading && shownMessages.length === 0 ? (
                        <ErrorState
                            title="Couldn't load this conversation"
                            error="Check your connection and try again."
                            onRetry={() => void reset()}
                        />
                    ) : isColdStart ? (
                        <div className="w-full max-w-chat-measure flex flex-col gap-[14px]">
                            <ColdStartHero
                                agentName={agentName}
                                agentDisplayName={agentDisplayName}
                                agentDescription={agentDescription}
                                agentColor={agentColor}
                            />
                            <StarterPromptGrid
                                starterPrompts={starterPrompts}
                                onSendStarter={(text) => chatInputRef.current?.send(text)}
                            />
                        </div>
                    ) : (
                        <div className={cn("flex flex-col", artifactPaneOpen ? "gap-[12px]" : "gap-chat-turn")}>
                            {(hasMore && !isNewChat && !newlyCreatedConversationIdRef.current && !isCreatingConversationRef.current) && (
                                <div ref={sentinelRef} className="h-2 w-full opacity-0" aria-hidden="true" />
                            )}
                            {loadingMore && (
                                <div role="status" className="text-xs text-muted-foreground text-center py-2">
                                    Loading previous messages...
                                </div>
                            )}
                            {groupTurnRows(shownMessages).map((group) => {
                              const rows = group.map((index) => {
                                const message = shownMessages[index];
                                let precedingUserMessage: string | undefined;
                                if (message.from === 'assistant') {
                                    for (let i = index - 1; i >= 0; i--) {
                                        if (shownMessages[i].from === 'user') {
                                            precedingUserMessage = shownMessages[i].versions[0]?.content;
                                            break;
                                        }
                                    }
                                }
                                return (
                                    <ChatMessageComponent
                                        key={message.key}
                                        message={message}
                                        agentModel={agentModel ?? undefined}
                                        showActionsAtRest={index === lastAnswerIndex}
                                        showToolExecutionDetails={showToolExecutionDetails}
                                        status={status}
                                        loadingType={loadingType}
                                        onFeedback={handleFeedback}
                                        scrollToBottomAfterPaint={scrollToBottomAfterPaint}
                                        precedingUserMessage={precedingUserMessage}
                                        onRegenerate={handleRegenerate}
                                        onSendText={(text) => chatInputRef.current?.send(text)}
                                        stillRunning={stalledRuns.has(message.key)}
                                        onCheckStatus={() => void checkStatus(message.key)}
                                        confirmationOverrides={resolvedConfirmations} confirmationResolutions={confirmationResolutions} onConfirmationUpdated={upsertConfirmation} onConfirmationDecided={handleConfirmationDecided}
                                    />
                                );
                              });
                              // Tool activity renders inside its answer, not as a detached row.
                              return rows.length === 1 ? rows[0] : (
                                  <div key={`group-${shownMessages[group[0]].key}`} className="flex flex-col gap-2">
                                      {rows}
                                  </div>
                              );
                            })}
                            {(status === 'submitted' || status === 'streaming') &&
                                shownMessages[shownMessages.length - 1]?.from === 'user' && <RunningLine />}
                            <PendingConfirmationCards confirmations={resolvedConfirmations} messages={messages} resolutions={confirmationResolutions} onUpdated={upsertConfirmation} onDecided={handleConfirmationDecided} />
                            {artifacts && artifacts.length > 0 && onOpenArtifact && (
                                <OutputsCard
                                    artifacts={artifacts}
                                    onOpenArtifact={onOpenArtifact}
                                    activeArtifactName={activeArtifactName}
                                />
                            )}
                        </div>
                    )}
                </div>
                </div>
            </div>
            {showJumpToBottom && (
                <Button
                    type="button"
                    variant="outline"
                    size="icon-sm"
                    className="absolute bottom-3 left-1/2 -translate-x-1/2 rounded-full bg-paper shadow-sm"
                    onClick={jumpToBottom}
                    aria-label="Jump to latest message"
                    title="Jump to latest message"
                    data-testid="jump-to-bottom"
                >
                    <ArrowDown className="size-4" />
                </Button>
            )}
            </div>
            <div className="max-w-4xl mx-auto w-full shrink-0">
            <ChatInput
                ref={chatInputRef}
                chatId={chatId}
                agentName={agentName}
                agentModel={agentModel}
                project={newConversationProject ?? undefined}
                onConversationCreated={onConversationCreated}
                onStatusChange={setStatus}
                onLoadingTypeChange={setLoadingType}
                isCreatingConversationRef={isCreatingConversationRef}
                newlyCreatedConversationIdRef={newlyCreatedConversationIdRef}
                setMessages={setMessages}
                scrollToBottomAfterPaint={scrollToBottomAfterPaint}
                allowFileUpload={allowFileUpload}
                maxUploadSizeMb={maxUploadSizeMb}
                runImmediately={runImmediately}
                artifactPaneOpen={artifactPaneOpen}
                hostedDeviceId={hostedDeviceId}
                pendingRunId={findPendingRunId(messages)}
                lastUserText={lastUserText(shownMessages)}
            />
            </div>
        </div>
    );
}
