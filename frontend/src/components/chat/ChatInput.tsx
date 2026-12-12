import { SourceMention } from '@/components/knowledge/mention/SourceMention';
import { useAgentKnows } from '@/components/knowledge/mention/useAgentKnows';
import { useState, useRef, useEffect, useCallback, useImperativeHandle, forwardRef } from "react";
import { toast } from "sonner";
import { ArrowUp, Mic, MicOff, Phone, PhoneOff, Plus, Square } from "lucide-react";
import { Button } from "../ui/button";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "../ui/tooltip";
import {
  sendMessage,
  streamingAvailable,
  refreshStreamingAvailability,
  withCreatedConversationId,
  createdConversationIdOf,
} from "@/services/streamChatApi";
import { patchMessage, streamToolHandlers, toolsUpdater, type ToolsUpdater } from "./stream/streamTools";
import { transcribeAudio, prepareMessageWithFile, uploadFileAttachment } from "@/services/chatApi";
import type { PrepareMessageWithFileFile, TranscribeAudioResponse, ClientToolCallPayload } from "@/services/chatApi";
import { executeClientToolCallsFromResponse } from "@/lib/clientToolDispatcher";
import { SpeechInput } from "@/components/ai-elements/speech-input";
import { ChatAttachmentCard } from "@/components/chat/ChatAttachmentCard";
import { getFileTypeInfo } from "@/utils/fileTypeUtils";
import { getFrappeErrorMessage } from "@/lib/frappe-error";
import { cn } from "@/lib/utils";
import type { MessageType } from './types';
import { cacheReasoning } from './chatMessageList.mappers';
import { cacheAgentNameForChat } from './useChatAgentIdentity';
import { useVoiceCall } from '@/hooks/useVoiceCall';
import { VoiceCallOverlay } from './VoiceCallOverlay';
import { useRunStop } from './composer/useRunStop';
import { dropRepliesAfterLastUser } from './regenerateTurn';
import { useConversationTools } from './composer/useConversationTools';
import { ToolsToggle } from './composer/ToolsToggle';
import { createSendLock, createStopGuard, releaseCreatingConversation } from './composer/sendGuard';
import { FailedRecordingBanner } from './composer/FailedRecordingBanner';
import { clearDraft, draftKey, loadDraft, saveDraft } from './composer/draftStore';
import { isImeEnter, micErrorMessage, shouldEscStop, shouldRecallLast } from './composer/inputGuards';
import { MAX_ATTACHMENTS, LIMIT_REASON_PREFIX, limitToastText, acceptFor, filesFromTransfer, hasFiles, planAdd } from './composer/attachments';
import { useUploadCapabilities } from './composer/useUploadCapabilities';
import { useComposerMode } from './composer/composerMode';
import { DesktopRunBanner } from './desktop/DesktopRunBanner';
import { DesktopRunError, parseDesktopRunFailure, rebindDesktopConversation } from '@/services/desktopHostApi';
import { refreshDesktopHosts } from '@/hooks/useDesktopHosts';
import { applyComposerHeight, ComposerScrollCue } from './composer/composerHeight';

export type LoadingType = 'default' | 'transcribing';

/**
 * Hang guard: if no terminal frame (complete/error) arrives within this
 * window of the last activity (send or streaming delta), the pending bubble
 * becomes an error card instead of loading forever.
 */
const RUN_RESPONSE_TIMEOUT_MS = 180_000;

export interface ChatInputHandle {
    /** `regenerate` re-runs the last user message server-side instead of sending it as a new turn. */
    send(text: string, options?: { regenerate?: boolean }): Promise<void>;
    insertText(text: string): void;
}

interface ChatInputProps {
    chatId: string | null;
    agentName: string;
    /** Current agent/conversation model, shown as an inline chip next to the keyboard hint. */
    agentModel?: string | null;
    /** HUF Project a brand-new conversation (no `chatId` yet) should be
     * created into. Ignored once a conversation already exists - its own
     * `project` is authoritative from then on. */
    project?: string;
    onConversationCreated?: (conversationId: string, agentName?: string) => void;
    onStatusChange: (status: 'submitted' | 'streaming' | 'ready' | 'error') => void;
    onLoadingTypeChange?: (type: LoadingType) => void;
    isCreatingConversationRef: React.MutableRefObject<boolean>;
    newlyCreatedConversationIdRef: React.MutableRefObject<string | null>;
    setMessages: React.Dispatch<React.SetStateAction<MessageType[]>>;
    scrollToBottomAfterPaint?: (instant?: boolean) => void;
    allowFileUpload?: boolean;
    maxUploadSizeMb?: number | null;
    /**
     * Agent policy: run turns directly (no queue). When true and the SSE
     * endpoint is reachable, the chat streams; otherwise turns are
     * queue-first.
     */
    runImmediately?: boolean;
    /** Spec 28.2 — ARTIFACT OPEN: when the artifact pane is open, the
     * composer collapses to a single-line box (no control row, no
     * disclaimer). Sending still works via Return; the attach/mic/send
     * controls are simply out of view until the pane is closed again. */
    artifactPaneOpen?: boolean;
    /** Device id when the open conversation is hosted on a desktop. Such turns always use the
     * request/response path (never SSE), because the server pins them to that computer and may
     * answer with a structured "offline / rebind / remote off" result instead of a run. */
    hostedDeviceId?: string | null;
    /** Newest Queued/Started run of the open conversation (drives Stop for queued runs). */
    pendingRunId?: string | null;
    /** Text of the newest user message; ArrowUp in an empty composer recalls it. */
    lastUserText?: string;
}

const VOICE_OFF_HINT = "Voice is off for this agent. Turn on Voice calls in the agent's Channels settings to dictate or record.";

interface PendingFile {
    id: string;
    file: File;
    name: string;
    fileId?: string;
    fileUrl?: string;
    status: 'uploading' | 'ready' | 'error';
    error?: string;
}

export const ChatInput = forwardRef<ChatInputHandle, ChatInputProps>(function ChatInput({
    chatId,
    agentName,
    agentModel,
    project,
    onConversationCreated,
    onStatusChange,
    onLoadingTypeChange,
    isCreatingConversationRef,
    newlyCreatedConversationIdRef,
    setMessages,
    scrollToBottomAfterPaint,
    allowFileUpload = false,
    maxUploadSizeMb,
    runImmediately = false,
    artifactPaneOpen = false,
    hostedDeviceId = null,
    pendingRunId = null,
    lastUserText = '',
}: ChatInputProps, ref) {
    const currentDraftKey = draftKey(chatId, agentName);
    const [message, setMessage] = useState(() => loadDraft(currentDraftKey));
    // Unsent text follows the conversation (or the agent, for a new chat) across switches in this session.
    const draftKeyRef = useRef(currentDraftKey);
    useEffect(() => {
        if (draftKeyRef.current !== currentDraftKey) {
            draftKeyRef.current = currentDraftKey;
            setMessage(loadDraft(currentDraftKey));
            return;
        }
        saveDraft(currentDraftKey, message);
    }, [currentDraftKey, message]);
    // A hosted-conversation turn the server declined (desktop offline, workspace changed, remote
    // control off). `text` is the message to send again on Retry.
    const [desktopFailure, setDesktopFailure] = useState<{ error: DesktopRunError; text: string } | null>(null);
    // Recording whose transcription failed: kept so the same take can be retried or discarded.
    const [failedRecording, setFailedRecording] = useState<Blob | null>(null);
    const [desktopBannerBusy, setDesktopBannerBusy] = useState(false);
    const [desktopBannerNote, setDesktopBannerNote] = useState<string | null>(null);
    const [isSubmitting, setIsSubmitting] = useState(false);
    // True only while the current turn is actually going over SSE — the only
    // path with a real in-flight request a "Stop" button can cancel. The
    // queue-first REST path resolves as a quick ack, not a long stream.
    const [isStreamingResponse, setIsStreamingResponse] = useState(false);
    // User-triggered cancellation for the in-flight streaming request. Not
    // the internal 3s connectivity guard in streamChatApi.ts — that guard
    // has its own job and is untouched by this.
    const abortControllerRef = useRef<AbortController | null>(null);
    // Synchronous single-flight guard: `isSubmitting` only updates after a render,
    // so rapid Enter/click would otherwise send the same message twice.
    const sendLockRef = useRef(createSendLock());
    // Send turns into Stop in the same spot: the second click of a double-click must not land on it.
    const stopGuardRef = useRef(createStopGuard());
    // Per-conversation tools switch (default on). Applies to the next run; a new chat passes it on create.
    const { toolsEnabled, toolsEnabledRef, toggleTools, persistOffForCreated } = useConversationTools(
        chatId,
        newlyCreatedConversationIdRef,
    );
    const textareaRef = useRef<HTMLTextAreaElement>(null);
    const knownSources = useAgentKnows(agentName);
    const isAudioRecordingFlowRef = useRef(false);
    const fileInputRef = useRef<HTMLInputElement>(null);
    // Hang guard refs (see RUN_RESPONSE_TIMEOUT_MS): the pending bubble
    // becomes an error card if no terminal frame arrives in time.
    const runTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
    const lastRunActivityRef = useRef(0);
    const runTimedOutRef = useRef(false);
    // Files staged for the next message (picker, drop or paste). Each uploads on its own.
    const [pendingFiles, setPendingFiles] = useState<PendingFile[]>([]);
    const [dragActive, setDragActive] = useState(false);
    const uploading = pendingFiles.some((f) => f.status === 'uploading');
    const hasPending = pendingFiles.length > 0;

    // "Talk to this agent" voice call; call/dictation follow the agent's modality.
    const composerMode = useComposerMode(agentName);
    const voiceOnly = composerMode === 'voice';
    const showVoice = composerMode !== 'text';
    // What the model can read: narrows the picker and rejects early with the right reason.
    const uploadCaps = useUploadCapabilities(agentName, agentModel, allowFileUpload);
    const voiceCall = useVoiceCall(agentName, chatId ?? undefined);
    const voiceCallErrorRef = useRef<string | null>(null);
    useEffect(() => {
        if (voiceCall.status === 'error' && voiceCall.error && voiceCall.error !== voiceCallErrorRef.current) {
            voiceCallErrorRef.current = voiceCall.error;
            toast.error(voiceCall.error);
        }
        if (voiceCall.status !== 'error') {
            voiceCallErrorRef.current = null;
        }
    }, [voiceCall.status, voiceCall.error]);

    const handleStartVoiceCall = useCallback(() => {
        void voiceCall.start();
    }, [voiceCall]);

    const handleEndVoiceCall = useCallback(() => {
        void voiceCall.stop();
    }, [voiceCall]);

    // Which view represents a live/connecting call: the full-viewport
    // overlay (default) or the collapsed compact bar. Purely a UI
    // preference — unrelated to useVoiceCall's own state machine — so it
    // lives here rather than inside the hook. Each new call defaults back
    // to the prominent overlay, so a "minimized" choice from a previous
    // call never carries over.
    const [isVoiceOverlayMinimized, setIsVoiceOverlayMinimized] = useState(false);
    const prevVoiceStatusRef = useRef(voiceCall.status);
    useEffect(() => {
        if (prevVoiceStatusRef.current === 'idle' && voiceCall.status === 'connecting') {
            setIsVoiceOverlayMinimized(false);
        }
        prevVoiceStatusRef.current = voiceCall.status;
    }, [voiceCall.status]);

    const clearRunTimeout = useCallback(() => {
        if (runTimeoutRef.current) {
            clearTimeout(runTimeoutRef.current);
            runTimeoutRef.current = null;
        }
    }, []);

    useEffect(() => clearRunTimeout, [clearRunTimeout]);

    const armRunTimeout = useCallback((assistantKey: string) => {
        clearRunTimeout();
        runTimedOutRef.current = false;
        lastRunActivityRef.current = Date.now();
        const check = () => {
            const remaining = RUN_RESPONSE_TIMEOUT_MS - (Date.now() - lastRunActivityRef.current);
            if (remaining > 0) {
                // Activity seen recently (streaming deltas) — check again later.
                runTimeoutRef.current = setTimeout(check, remaining);
                return;
            }
            runTimedOutRef.current = true;
            onStatusChange('error');
            setMessages((prev) =>
                prev.map((msg) =>
                    msg.key === assistantKey && !msg.runStatus
                        ? { ...msg, runStatus: 'Failed' as const, error: 'No response from agent (timeout)' }
                        : msg
                )
            );
        };
        runTimeoutRef.current = setTimeout(check, RUN_RESPONSE_TIMEOUT_MS);
    }, [clearRunTimeout, onStatusChange, setMessages]);

    const markAssistantError = useCallback((assistantKey: string, errorText: string) => {
        setMessages((prev) =>
            prev.map((msg) =>
                msg.key === assistantKey
                    ? {
                        ...msg,
                        runStatus: 'Failed' as const,
                        error: errorText,
                        versions: [{ id: msg.versions[0]?.id ?? assistantKey, content: '' }],
                    }
                    : msg
            )
        );
    }, [setMessages]);
    
    const MIN_HEIGHT = 60;
    const [draftOverflows, setDraftOverflows] = useState(false);

    // Auto-focus input field when chat window opens or chatId changes
    useEffect(() => {
        // Small delay to ensure DOM is ready
        const timer = setTimeout(() => {
            if (textareaRef.current) {
                textareaRef.current.focus();
            }
        }, 100);

        return () => clearTimeout(timer);
    }, [chatId]);

    const runAgentAndUpdateAssistant = useCallback(
        async (params: {
            message: string;
            conversationId: string | undefined;
            assistantMessageId: string;
            updateAssistantContent: (content: string) => void;
            updateAssistantReasoning?: (reasoning: string) => void;
            updateAssistantTools?: ToolsUpdater;
            skipUserMessage?: boolean;
            regenerate?: boolean;
            files?: PrepareMessageWithFileFile[];
            signal?: AbortSignal;
        }) => {
            // Queue-first by default: turns go through the REST path and
            // reconcile from run lifecycle socket events. SSE streaming is the
            // explicit direct-execution mode, used only for agents with the
            // advanced `run_immediately` policy when the stream endpoint is
            // reachable.
            // SSE create carries `tools_enabled`, so a new tools-off chat can stream too.
            const useStreaming = streamingAvailable && runImmediately && !hostedDeviceId;
            armRunTimeout(params.assistantMessageId);
            const trackActivity = (content: string) => {
                lastRunActivityRef.current = Date.now();
                params.updateAssistantContent(content);
            };
            const trackReasoningActivity = (reasoning: string) => {
                lastRunActivityRef.current = Date.now();
                params.updateAssistantReasoning?.(reasoning);
            };
            try {
                const response = await sendMessage(
                    {
                        agent: agentName,
                        message: params.message,
                        conversationId: params.conversationId,
                        skipUserMessage: params.skipUserMessage,
                        regenerate: params.regenerate,
                        files: params.files,
                        // Only relevant the first time a conversation is created -
                        // once `conversationId` exists the project is already set
                        // on the document (moving it happens via ConversationMenu).
                        project: params.conversationId ? undefined : project,
                        toolsEnabled: params.conversationId ? undefined : toolsEnabledRef.current,
                    },
                    {
                        useStreaming,
                        onDelta: useStreaming ? trackActivity : undefined,
                        onReasoningDelta: useStreaming ? trackReasoningActivity : undefined,
                        ...(useStreaming ? streamToolHandlers(params.updateAssistantTools) : {}),
                        skipUserMessage: params.skipUserMessage,
                        files: params.files,
                        signal: params.signal,
                    }
                );
                const msg = response.message as Record<string, unknown>;
                // A failed run must surface as an error card, not an assistant
                // bubble or an endless loading state. `new_conversation` nests the
                // run ack under `msg.run`; `send_message_to_conversation` flattens it.
                const runAck = msg?.run as Record<string, unknown> | undefined;
                // Second delivery path for client-side tool calls, alongside the
                // `frontend_tool_call_initiated` socket event: the queue-first
                // design treats realtime events as best-effort, so a dropped
                // socket event must not be the only way a tool call gets run.
                // `send_message_to_conversation` flattens `client_side_tool_calls`
                // at the top level; `new_conversation` nests it under `msg.run`.
                const clientSideToolCalls =
                    (msg?.client_side_tool_calls as ClientToolCallPayload[] | undefined) ??
                    (runAck?.client_side_tool_calls as ClientToolCallPayload[] | undefined);
                executeClientToolCallsFromResponse(clientSideToolCalls);
                const runSuccess = (msg?.success as boolean | undefined) ?? (runAck?.success as boolean | undefined);
                // A hosted conversation the server could not pin to its desktop answers with a
                // structured failure and creates nothing: surface it as a banner, not a failed run.
                const desktopFailureResult = parseDesktopRunFailure(msg) ?? parseDesktopRunFailure(runAck);
                if (desktopFailureResult) throw desktopFailureResult;
                if (runSuccess === false) {
                    const errorText =
                        (msg?.error as string) ||
                        (runAck?.error as string) ||
                        'The agent run failed.';
                    throw withCreatedConversationId(
                        new Error(errorText),
                        chatId ? undefined : ((msg?.conversation_id as string) || (runAck?.conversation_id as string) || undefined),
                    );
                }
                const conversationId =
                    (msg?.conversation_id as string) ??
                    (runAck?.conversation_id as string);
                const responseTextRaw = runAck?.response ?? msg?.response;
                const responseText = typeof responseTextRaw === 'string' ? responseTextRaw : '';
                // `new_conversation` nests the run ack under `msg.run`; `send_message_to_conversation`
                // returns it flattened at the top level. Check both, like the other run fields below —
                // otherwise the very first message in a brand-new conversation is never marked queued,
                // so the pending bubble never gets `runStatus` and the polling fallback never engages.
                const queued =
                    msg?.queued === true || runAck?.queued === true;
                // Streaming too: a reply recovered after a gateway timeout sent no deltas.
                if (responseText && !queued) {
                    trackActivity(responseText);
                }
                const agentMessageId =
                    (msg?.agent_message_id as string) ||
                    (runAck?.agent_message_id as string) ||
                    undefined;
                const agentRunId =
                    (msg?.agent_run_id as string) ||
                    (runAck?.agent_run_id as string) ||
                    undefined;
                const status =
                    (msg?.status as string | undefined) ??
                    (runAck?.status as string | undefined);
                return { conversationId, agentMessageId, agentRunId, queued, status };
            } finally {
                clearRunTimeout();
            }
        },
        [agentName, project, runImmediately, hostedDeviceId, armRunTimeout, clearRunTimeout, toolsEnabledRef]
    );

    const syncAssistantMessageId = useCallback(
        (tempId: string, realId: string, content?: string) => {
            setMessages((prev) =>
                prev.map((msg) => {
                    if (msg.key !== tempId) return msg;
                    const existingContent = content ?? msg.versions[0]?.content ?? '';
                    // Cache reasoning so it survives a ChatMessageList remount
                    // (e.g. new-conversation navigation that resets prev=[]).
                    if (msg.reasoning) cacheReasoning(realId, msg.reasoning);
                    return {
                        ...msg,
                        key: realId,
                        versions: [{ id: realId, content: existingContent }],
                    };
                })
            );
        },
        [setMessages]
    );

    const linkUserMessageToRun = useCallback(
        (userMessageKey: string, agentRunId: string) => {
            setMessages((prev) =>
                prev.map((msg) =>
                    msg.key === userMessageKey ? { ...msg, agentRunId } : msg
                )
            );
        },
        [setMessages]
    );

    const readFileAsBase64 = useCallback((file: File): Promise<string> => {
        return new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onloadend = () => {
                const result = reader.result as string;
                resolve(result.includes(',') ? result.split(',')[1] : result ?? '');
            };
            reader.onerror = reject;
            reader.readAsDataURL(file);
        });
    }, []);

    const sendTextMessage = useCallback(async (text: string, sendOptions?: { regenerate?: boolean }) => {
        if (!text || !agentName) return;
        const regenerate = !!sendOptions?.regenerate && !!chatId;
        if (!sendLockRef.current.tryAcquire()) return;
        stopGuardRef.current.markSent();

        setIsSubmitting(true);
        onStatusChange('submitted');
        const controller = new AbortController();
        abortControllerRef.current = controller;
        const willStream = streamingAvailable && runImmediately && !hostedDeviceId;
        setIsStreamingResponse(willStream);
        setDesktopFailure(null);
        setDesktopBannerNote(null);

        const userMessageKey = `user-${Date.now()}`;
        if (regenerate) {
            // The server re-runs the stored user message: no new user bubble, and the
            // superseded reply (answer, tool rows, error) leaves the transcript right away.
            setMessages((prev) => dropRepliesAfterLastUser(prev));
        } else {
            const userMessage: MessageType = {
                key: userMessageKey,
                from: 'user',
                versions: [{ id: userMessageKey, content: text }],
            };
            setMessages((prev) => [...prev, userMessage]);
            setMessage('');
            clearDraft(draftKeyRef.current);
        }
        if (textareaRef.current) textareaRef.current.focus();

        const assistantMessageId = `assistant-${Date.now()}`;
        setMessages((prev) => [
            ...prev,
            { key: assistantMessageId, from: 'assistant' as const, versions: [{ id: assistantMessageId, content: '' }] },
        ]);

        const updateAssistantContent = (content: string) => {
            setMessages((prev) =>
                prev.map((msg) =>
                    msg.key === assistantMessageId
                        ? { ...msg, versions: [{ id: assistantMessageId, content }] }
                        : msg
                )
            );
            scrollToBottomAfterPaint?.(false);
        };
        const updateAssistantReasoning = (reasoning: string) => {
            patchMessage(setMessages, assistantMessageId, { reasoning, reasoningStreaming: true });
            scrollToBottomAfterPaint?.(false);
        };

        const updateAssistantTools = toolsUpdater(setMessages, assistantMessageId);
        let assistantKey = assistantMessageId;
        try {
            if (!chatId) isCreatingConversationRef.current = true;
            const { conversationId, agentMessageId, agentRunId, queued } = await runAgentAndUpdateAssistant({
                message: text,
                conversationId: chatId ?? undefined,
                assistantMessageId,
                updateAssistantContent,
                updateAssistantReasoning,
                updateAssistantTools,
                signal: controller.signal,
                regenerate,
            });
            if (runTimedOutRef.current) {
                // Hang guard already converted the bubble to an error card.
                isCreatingConversationRef.current = false;
                return;
            }
            assistantKey = (queued && agentRunId) ? agentRunId : assistantMessageId;
            setMessages((prev) =>
                prev.map((msg) =>
                    (msg.key === assistantKey || msg.key === assistantMessageId)
                        ? { ...msg, reasoningStreaming: false }
                        : msg
                )
            );
            if (queued && agentRunId) {
                if (!regenerate) linkUserMessageToRun(userMessageKey, agentRunId);
                setMessages((prev) =>
                    prev.map((msg) =>
                        msg.key === assistantMessageId
                            ? { ...msg, key: agentRunId, runStatus: 'Queued' as const, versions: [{ id: agentRunId, content: '' }] }
                            : msg
                    )
                );
            }
            if (agentMessageId && !queued) {
                syncAssistantMessageId(assistantKey, agentMessageId);
            }
            onStatusChange('ready');
            if (conversationId && onConversationCreated) {
                newlyCreatedConversationIdRef.current = conversationId;
                cacheAgentNameForChat(conversationId, agentName);
                onConversationCreated(conversationId, agentName);
            }
            releaseCreatingConversation(isCreatingConversationRef, !!(conversationId && onConversationCreated));
            setTimeout(() => textareaRef.current?.focus(), chatId ? 100 : 200);
        } catch (error) {
            if (error instanceof DesktopRunError) {
                // Nothing was created: take the optimistic bubbles back, put the text back in the
                // composer, and explain what to do. Streaming stays available.
                isCreatingConversationRef.current = false;
                onStatusChange('ready');
                setMessages((prev) =>
                    prev.filter((msg) => msg.key !== userMessageKey && msg.key !== assistantKey && msg.key !== assistantMessageId)
                );
                if (!regenerate) setMessage((current) => current || text);
                setDesktopFailure({ error, text });
                return;
            }
            // One failed send must not turn streaming off for the whole session (B-07):
            // re-probe the endpoint instead and keep the flag unless the ping itself fails.
            if (streamingAvailable) void refreshStreamingAvailability();
            isCreatingConversationRef.current = false;
            onStatusChange('error');
            const errorText = error instanceof Error ? error.message : 'An error occurred';
            if (!runTimedOutRef.current) {
                // Replace the pending bubble with an error card (never a fake
                // assistant bubble or an endless loading state).
                markAssistantError(assistantKey, errorText);
            }
            // The server created the conversation before the run failed: adopt it so the
            // URL leaves /chat/new and the follow-up reuses it (no orphan).
            const createdId = chatId ? undefined : createdConversationIdOf(error);
            if (createdId && onConversationCreated) {
                newlyCreatedConversationIdRef.current = createdId;
                cacheAgentNameForChat(createdId, agentName);
                onConversationCreated(createdId, agentName);
                releaseCreatingConversation(isCreatingConversationRef, true);
            }
            toast.error('Failed to send message', {
                description: errorText,
            });
        } finally {
            setIsSubmitting(false);
            setIsStreamingResponse(false);
            abortControllerRef.current = null;
            sendLockRef.current.release();
        }
    }, [agentName, chatId, onConversationCreated, onStatusChange, isCreatingConversationRef, newlyCreatedConversationIdRef, setMessages, scrollToBottomAfterPaint, runAgentAndUpdateAssistant, syncAssistantMessageId, linkUserMessageToRun, markAssistantError, runImmediately, hostedDeviceId, toolsEnabledRef]);

    useImperativeHandle(ref, () => ({
        send: sendTextMessage,
        insertText: (t) => { setMessage((m) => (m ? `${m.trimEnd()} ` : '') + t); textareaRef.current?.focus(); },
    }));

    const { canStop, handleStop: stopRun } = useRunStop({
        isStreaming: isStreamingResponse, pendingRunId, hasDraft: !!message.trim() || hasPending, abortControllerRef, setMessages,
    });
    const handleStop = useCallback(() => {
        if (stopGuardRef.current.blocked()) return;
        stopRun();
    }, [stopRun]);

    const formRef = useRef<HTMLFormElement>(null);
    // Esc stops generation unless a menu, dialog, pane or other field owns the key.
    useEffect(() => {
        if (!canStop) return;
        const onKey = (e: KeyboardEvent) => {
            if (!shouldEscStop({ key: e.key, defaultPrevented: e.defaultPrevented, canStop, paneOpen: artifactPaneOpen, target: e.target, composerEl: formRef.current })) return;
            e.preventDefault();
            handleStop();
        };
        document.addEventListener('keydown', onKey);
        return () => document.removeEventListener('keydown', onKey);
    }, [canStop, artifactPaneOpen, handleStop]);

    const handleDesktopRetry = useCallback(async () => {
        if (!desktopFailure || isSubmitting) return;
        setDesktopBannerBusy(true);
        try {
            await sendTextMessage(desktopFailure.text);
        } finally {
            setDesktopBannerBusy(false);
        }
    }, [desktopFailure, isSubmitting, sendTextMessage]);

    const handleDesktopRebind = useCallback(async () => {
        if (!chatId || !desktopFailure || isSubmitting) return;
        const failed = desktopFailure;
        setDesktopBannerBusy(true);
        setDesktopBannerNote(null);
        try {
            const result = await rebindDesktopConversation(chatId);
            if (result.ok) {
                window.dispatchEvent(
                    new CustomEvent('huf:conversation-host-changed', { detail: { conversationId: chatId } })
                );
                void refreshDesktopHosts();
                toast.success('Conversation moved to the open workspace');
                setDesktopFailure(null);
                await sendTextMessage(failed.text);
                return;
            }
            const err = result.error;
            if (err?.code === 'desktop_offline') {
                setDesktopFailure({
                    error: new DesktopRunError('desktop_offline', err.message, {
                        lastSeen: err.lastSeen ?? null,
                        hostLabel: failed.error.hostLabel,
                    }),
                    text: failed.text,
                });
            } else if (err?.code === 'run_in_progress') {
                setDesktopBannerNote('A turn is still running. Wait for it to finish, then rebind.');
            } else {
                setDesktopBannerNote(err?.message ?? 'The conversation could not be rebound.');
            }
        } catch (error) {
            setDesktopBannerNote(error instanceof Error ? error.message : 'The conversation could not be rebound.');
        } finally {
            setDesktopBannerBusy(false);
        }
    }, [chatId, desktopFailure, isSubmitting, sendTextMessage]);

    const handleSubmit = useCallback(async (e: React.FormEvent) => {
        e.preventDefault();

        const readyFiles = pendingFiles.filter((f) => f.status === 'ready' && !!f.fileId);
        const hasStagedFile = readyFiles.length > 0;
        if ((!message.trim() && !hasStagedFile) || !agentName || isSubmitting || uploading) {
            return;
        }

        if (hasStagedFile) {
            const pendingFile = readyFiles[0];
            if (!sendLockRef.current.tryAcquire()) return;
            stopGuardRef.current.markSent();
            const stagedFile = pendingFile.file;
            const messageText = message.trim();
            const displayContent = messageText || `📎 ${pendingFile.name}`;
            const typeInfo = getFileTypeInfo(stagedFile);
            const previewUrl = typeInfo.isImage ? URL.createObjectURL(stagedFile) : undefined;

            setIsSubmitting(true);
            onStatusChange('submitted');
            const controller = new AbortController();
            abortControllerRef.current = controller;
            setIsStreamingResponse(streamingAvailable && runImmediately);

            const userMessageKey = `user-${Date.now()}`;
            const userMessage: MessageType = {
                key: userMessageKey,
                from: 'user',
                versions: [{ id: userMessageKey, content: displayContent }],
                attachment: {
                    name: pendingFile.name,
                    label: typeInfo.label,
                    previewUrl,
                },
                moreAttachments: readyFiles.slice(1).map((f) => {
                    const info = getFileTypeInfo(f.file);
                    return {
                        name: f.name,
                        label: info.label,
                        previewUrl: info.isImage ? URL.createObjectURL(f.file) : undefined,
                    };
                }),
            };
            setMessages((prev) => [...prev, userMessage]);
            setMessage('');
            clearDraft(draftKeyRef.current);
            const sentFileId = pendingFile.fileId as string;
            const sentFileName = pendingFile.name;
            const sentIds = new Set(readyFiles.map((f) => f.id));
            setPendingFiles((prev) => prev.filter((f) => !sentIds.has(f.id)));

            const assistantMessageId = `assistant-${Date.now()}`;
            setMessages((prev) => [
                ...prev,
                { key: assistantMessageId, from: 'assistant' as const, versions: [{ id: assistantMessageId, content: '' }] },
            ]);

            const updateAssistantContent = (content: string) => {
                setMessages((prev) =>
                    prev.map((msg) =>
                        msg.key === assistantMessageId
                            ? { ...msg, versions: [{ id: assistantMessageId, content }] }
                            : msg
                    )
                );
                scrollToBottomAfterPaint?.(false);
            };
            const updateAssistantReasoning = (reasoning: string) => {
                setMessages((prev) =>
                    prev.map((msg) =>
                        msg.key === assistantMessageId
                            ? { ...msg, reasoning, reasoningStreaming: true }
                            : msg
                    )
                );
                scrollToBottomAfterPaint?.(false);
            };
            let assistantKey = assistantMessageId;

            let runPhase = false;
            let preparedConversationId: string | undefined;
            try {
                const prepareRes = await prepareMessageWithFile({
                    file_id: sentFileId,
                    filename: sentFileName,
                    agent: agentName,
                    conversation: chatId ?? undefined,
                    message: messageText,
                });

                if (!chatId) preparedConversationId = prepareRes?.conversation_id || undefined;
                if (!prepareRes?.success || !prepareRes.agent_prompt) {
                    throw new Error(
                        typeof prepareRes?.error === 'string'
                            ? prepareRes.error
                            : getFrappeErrorMessage(prepareRes?.error) || 'Failed to prepare file'
                    );
                }

                if (prepareRes.is_audio) {
                    setMessages((prev) =>
                        prev.map((msg) =>
                            msg.key === userMessageKey
                                ? {
                                    ...msg,
                                    kind: 'Audio',
                                    voiceMessage: prepareRes.voice_message,
                                    sttModel: prepareRes.stt_model,
                                    versions: [{ id: userMessageKey, content: prepareRes.transcript || prepareRes.agent_prompt || '' }],
                                    attachment: undefined,
                                    attachments: undefined
                                }
                                : msg
                        )
                    );
                }

                // More than one file: each gets its own message record in the same conversation; the run sees them all.
                const extraFiles: NonNullable<typeof prepareRes.files> = [];
                for (const extra of readyFiles.slice(1)) {
                    const extraRes = await prepareMessageWithFile({
                        file_id: extra.fileId as string,
                        filename: extra.name,
                        agent: agentName,
                        conversation: prepareRes.conversation_id ?? chatId ?? undefined,
                        message: '',
                    });
                    if (!extraRes?.success) {
                        throw new Error(
                            typeof extraRes?.error === 'string'
                                ? extraRes.error
                                : getFrappeErrorMessage(extraRes?.error) || `Failed to prepare ${extra.name}`
                        );
                    }
                    extraFiles.push(...(extraRes.files ?? []));
                }

                if (!chatId) isCreatingConversationRef.current = true;
                // prepare created the conversation without the flag: switch tools off before the run.
                if (!chatId && prepareRes.conversation_id) await persistOffForCreated(prepareRes.conversation_id);

                runPhase = true;
                const { conversationId, agentMessageId, agentRunId, queued } = await runAgentAndUpdateAssistant({
                    message: prepareRes.agent_prompt,
                    conversationId: prepareRes.conversation_id ?? chatId ?? undefined,
                    assistantMessageId,
                    updateAssistantContent,
                    updateAssistantReasoning,
                    skipUserMessage: true,
                    files: [...(prepareRes.files ?? []), ...extraFiles],
                    signal: controller.signal,
                });
                if (runTimedOutRef.current) {
                    // Hang guard already converted the bubble to an error card.
                    isCreatingConversationRef.current = false;
                    return;
                }

                assistantKey = (queued && agentRunId) ? agentRunId : assistantMessageId;
                setMessages((prev) =>
                    prev.map((msg) =>
                        (msg.key === assistantKey || msg.key === assistantMessageId)
                            ? { ...msg, reasoningStreaming: false }
                            : msg
                    )
                );
                if (queued && agentRunId) {
                    linkUserMessageToRun(userMessageKey, agentRunId);
                    setMessages((prev) =>
                        prev.map((msg) =>
                            msg.key === assistantMessageId
                                ? { ...msg, key: agentRunId, runStatus: 'Queued' as const, versions: [{ id: agentRunId, content: '' }] }
                                : msg
                        )
                    );
                }

                if (agentMessageId && !queued) {
                    syncAssistantMessageId(assistantKey, agentMessageId);
                }
                onStatusChange('ready');
                if (conversationId && onConversationCreated) {
                    newlyCreatedConversationIdRef.current = conversationId;
                    cacheAgentNameForChat(conversationId, agentName);
                    onConversationCreated(conversationId, agentName);
                }
                releaseCreatingConversation(isCreatingConversationRef, !!(conversationId && onConversationCreated));
                setTimeout(() => textareaRef.current?.focus(), chatId ? 100 : 200);
            } catch (error) {
                if (runTimedOutRef.current) {
                    isCreatingConversationRef.current = false;
                    return;
                }
                if (streamingAvailable && !(error instanceof DesktopRunError)) void refreshStreamingAvailability();
                isCreatingConversationRef.current = false;
                onStatusChange('error');
                const errorText = error instanceof Error ? error.message : 'Failed to send file';
                if (runPhase) {
                    // The file was accepted; the run itself failed — show an
                    // error card instead of swallowing the user message.
                    markAssistantError(assistantKey, errorText);
                    const createdId = chatId ? undefined : (createdConversationIdOf(error) ?? preparedConversationId);
                    if (createdId && onConversationCreated) {
                        newlyCreatedConversationIdRef.current = createdId;
                        cacheAgentNameForChat(createdId, agentName);
                        onConversationCreated(createdId, agentName);
                        releaseCreatingConversation(isCreatingConversationRef, true);
                    }
                } else {
                    setPendingFiles((prev) => [
                        ...readyFiles.map((f) => ({ ...f, status: 'error' as const, error: errorText })),
                        ...prev,
                    ]);
                    setMessages((prev) =>
                        prev.filter((msg) => msg.key !== userMessageKey && msg.key !== assistantKey)
                    );
                }
                toast.error('Failed to send message with attachment', {
                    description: errorText,
                });
            } finally {
                setIsSubmitting(false);
                setIsStreamingResponse(false);
                abortControllerRef.current = null;
                sendLockRef.current.release();
            }
            return;
        }

        await sendTextMessage(message.trim());
    }, [message, agentName, pendingFiles, uploading, isSubmitting, sendTextMessage, onStatusChange, chatId, onConversationCreated, isCreatingConversationRef, newlyCreatedConversationIdRef, setMessages, scrollToBottomAfterPaint, runAgentAndUpdateAssistant, syncAssistantMessageId, linkUserMessageToRun, markAssistantError, runImmediately, persistOffForCreated, toolsEnabledRef]);

    const handleAudioRecorded = useCallback(async (blob: Blob): Promise<string> => {
        const filename = `recording-${Date.now()}.webm`;
        const reader = new FileReader();
        const b64 = await new Promise<string>((resolve, reject) => {
            reader.onloadend = () => {
                const result = reader.result as string;
                const base64 = result.includes(',') ? result.split(',')[1] : result;
                resolve(base64 ?? '');
            };
            reader.onerror = reject;
            reader.readAsDataURL(blob);
        });

        const userMessageKey = `user-${Date.now()}`;
        const assistantMessageId = `assistant-${Date.now()}`;
        setMessages((prev) => [
            ...prev,
            { key: assistantMessageId, from: 'assistant' as const, versions: [{ id: assistantMessageId, content: '' }] },
        ]);
        onStatusChange('submitted');
        onLoadingTypeChange?.('transcribing');

        const failTranscription = (title: string, description: string): never => {
            setFailedRecording(blob);
            setMessages((prev) => prev.filter((m) => m.key !== assistantMessageId));
            onStatusChange('error');
            onLoadingTypeChange?.('default');
            isCreatingConversationRef.current = false;
            toast.error(title, { description });
            throw new Error(description);
        };

        let res: TranscribeAudioResponse | undefined;
        try {
            res = await transcribeAudio({
                filename,
                b64data: b64,
                agent: agentName,
                conversation: chatId ?? undefined,
            });
        } catch (err) {
            failTranscription(
                'Transcription failed',
                err instanceof Error ? err.message : 'The audio could not be transcribed. Please try again.'
            );
        }

        if (!res?.success) {
            failTranscription(
                'Transcription failed',
                (typeof res?.error === 'string' && res.error) || 'The audio could not be transcribed. Please try again.'
            );
        }

        const transcript = (res?.transcript ?? '').trim();
        if (!transcript) {
            failTranscription(
                'No speech detected',
                'The recording was transcribed but no text was detected. Please try again and speak clearly.'
            );
        }

        setFailedRecording(null);
        isAudioRecordingFlowRef.current = true;
        setMessages((prev) => {
            const idx = prev.findIndex((m) => m.key === assistantMessageId);
            const userMessage: MessageType = {
                key: userMessageKey,
                from: 'user',
                kind: 'Audio',
                voiceMessage: res?.file_url,
                versions: [{ id: userMessageKey, content: transcript }],
            };
            if (idx < 0) return [...prev, userMessage];
            return [...prev.slice(0, idx), userMessage, ...prev.slice(idx)];
        });
        onLoadingTypeChange?.('default');
        if (!chatId) isCreatingConversationRef.current = true;
        const updateAssistantContent = (content: string) => {
            setMessages((prev) =>
                prev.map((m) =>
                    m.key === assistantMessageId ? { ...m, versions: [{ id: assistantMessageId, content }] } : m
                )
            );
            scrollToBottomAfterPaint?.(false);
        };
        const updateAssistantReasoning = (reasoning: string) => {
            setMessages((prev) =>
                prev.map((m) =>
                    m.key === assistantMessageId ? { ...m, reasoning, reasoningStreaming: true } : m
                )
            );
            scrollToBottomAfterPaint?.(false);
        };
        let currentAssistantKey = assistantMessageId;
        try {
            if (!chatId && res?.conversation_id) await persistOffForCreated(res.conversation_id);
            // The transcribe endpoint already persisted the user message;
            // skip persisting it again in the run (queue-first workers
            // otherwise add a second user message).
            const { agentMessageId, agentRunId, queued } = await runAgentAndUpdateAssistant({
                message: transcript,
                conversationId: res?.conversation_id,
                assistantMessageId,
                updateAssistantContent,
                updateAssistantReasoning,
                skipUserMessage: true,
            });
            if (runTimedOutRef.current) {
                // Hang guard already converted the bubble to an error card.
                isCreatingConversationRef.current = false;
                return transcript;
            }
            currentAssistantKey = (queued && agentRunId) ? agentRunId : assistantMessageId;
            setMessages((prev) =>
                prev.map((msg) =>
                    (msg.key === currentAssistantKey || msg.key === assistantMessageId)
                        ? { ...msg, reasoningStreaming: false }
                        : msg
                )
            );
            if (queued && agentRunId) {
                linkUserMessageToRun(userMessageKey, agentRunId);
                setMessages((prev) =>
                    prev.map((msg) =>
                        msg.key === assistantMessageId
                            ? { ...msg, key: agentRunId, runStatus: 'Queued' as const, versions: [{ id: agentRunId, content: '' }] }
                            : msg
                    )
                );
            }
            if (agentMessageId && !queued) {
                syncAssistantMessageId(currentAssistantKey, agentMessageId);
            }
            onStatusChange('ready');
            const createdByVoiceNote = !!(res?.conversation_id && onConversationCreated);
            if (res?.conversation_id && onConversationCreated) {
                newlyCreatedConversationIdRef.current = res.conversation_id;
                cacheAgentNameForChat(res.conversation_id, agentName);
                onConversationCreated(res.conversation_id, agentName);
            }
            // B-08: this path set the ref before the run and never cleared it.
            releaseCreatingConversation(isCreatingConversationRef, createdByVoiceNote);
            return transcript;
        } catch (agentErr) {
            isCreatingConversationRef.current = false;
            onStatusChange('error');
            const agentErrorText = agentErr instanceof Error ? agentErr.message : 'An error occurred';
            if (!runTimedOutRef.current) {
                markAssistantError(currentAssistantKey, agentErrorText);
            }
            toast.error('Failed to send message', {
                description: agentErrorText,
            });
            throw agentErr;
        }
    }, [agentName, chatId, onConversationCreated, onStatusChange, onLoadingTypeChange, isCreatingConversationRef, newlyCreatedConversationIdRef, setMessages, scrollToBottomAfterPaint, runAgentAndUpdateAssistant, syncAssistantMessageId, linkUserMessageToRun, markAssistantError, persistOffForCreated]);

    const handleRetryRecording = useCallback(() => {
        if (failedRecording) void handleAudioRecorded(failedRecording).catch(() => undefined);
    }, [failedRecording, handleAudioRecorded]);

    const handleTranscriptionChange = useCallback((text: string) => {
        if (isAudioRecordingFlowRef.current) {
            isAudioRecordingFlowRef.current = false;
            return;
        }
        setMessage((prev) => (prev ? `${prev} ${text}` : text));
    }, []);

    const patchPending = useCallback((id: string, patch: Partial<PendingFile>) => {
        // A file the user removed mid-upload is simply not found: its late result is dropped.
        setPendingFiles((prev) => prev.map((f) => (f.id === id ? { ...f, ...patch } : f)));
    }, []);

    const uploadOne = useCallback(async (item: PendingFile) => {
        if (!agentName) return;
        try {
            const b64 = await readFileAsBase64(item.file);
            const res = await uploadFileAttachment({
                filename: item.name,
                b64data: b64,
                agent: agentName,
            });
            if (!res?.success || !res.file_id) {
                patchPending(item.id, {
                    status: 'error',
                    error: typeof res?.error === 'string'
                        ? res.error
                        : getFrappeErrorMessage(res?.error) || 'Upload failed',
                });
                return;
            }
            patchPending(item.id, { fileId: res.file_id, fileUrl: res.file_url, status: 'ready', error: undefined });
            textareaRef.current?.focus();
        } catch (err) {
            patchPending(item.id, {
                status: 'error',
                error: getFrappeErrorMessage(err) || (err instanceof Error ? err.message : 'Upload failed'),
            });
        }
    }, [agentName, readFileAsBase64, patchPending]);

    // Picker, drop and paste all come through here.
    const addFiles = useCallback((files: File[]) => {
        if (!files.length || !agentName) return;
        if (!allowFileUpload) {
            toast.error('File uploads are disabled for this agent.');
            return;
        }
        const plan = planAdd(pendingFiles, files, {
            caps: uploadCaps,
            maxMb: maxUploadSizeMb ?? 25,
            modelLabel: agentModel,
        });
        const limitToast = limitToastText(plan.rejected);
        if (limitToast) toast.error(limitToast.title, { description: limitToast.description });
        const otherRejected = plan.rejected.filter((r) => !r.reason.startsWith(LIMIT_REASON_PREFIX));
        for (const r of otherRejected) toast.error(r.reason, { description: otherRejected.length > 1 ? r.name : undefined });
        if (!plan.accepted.length) return;
        const items: PendingFile[] = plan.accepted.map((file) => ({
            id: `f-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
            file,
            name: file.name,
            status: 'uploading',
        }));
        setPendingFiles((prev) => [...prev, ...items]);
        items.forEach((item) => void uploadOne(item));
    }, [agentName, allowFileUpload, pendingFiles, uploadCaps, maxUploadSizeMb, agentModel, uploadOne]);

    const handleFileSelected = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
        const files = Array.from(e.target.files ?? []);
        e.target.value = '';
        addFiles(files);
    }, [addFiles]);

    const removePending = useCallback((id: string) => {
        setPendingFiles((prev) => prev.filter((f) => f.id !== id));
    }, []);

    // Retry: re-upload when the upload failed, otherwise (the send failed) just make the staged file sendable again.
    const retryPending = useCallback((id: string) => {
        const item = pendingFiles.find((f) => f.id === id);
        if (!item) return;
        if (item.fileId) {
            patchPending(id, { status: 'ready', error: undefined });
            return;
        }
        patchPending(id, { status: 'uploading', error: undefined });
        void uploadOne({ ...item, status: 'uploading', error: undefined });
    }, [pendingFiles, patchPending, uploadOne]);

    const handlePaste = useCallback((e: React.ClipboardEvent) => {
        if (!hasFiles(e.clipboardData)) return;
        const files = filesFromTransfer(e.clipboardData);
        if (!files.length) return;
        e.preventDefault();
        addFiles(files);
    }, [addFiles]);

    const handleDragOver = useCallback((e: React.DragEvent) => {
        if (!hasFiles(e.dataTransfer)) return;
        e.preventDefault();
        setDragActive(true);
    }, []);

    const handleDragLeave = useCallback((e: React.DragEvent) => {
        if (e.currentTarget.contains(e.relatedTarget as Node | null)) return;
        setDragActive(false);
    }, []);

    const handleDrop = useCallback((e: React.DragEvent) => {
        if (!hasFiles(e.dataTransfer)) return;
        e.preventDefault(); // never let the browser navigate to a dropped file
        setDragActive(false);
        if (isSubmitting) return;
        addFiles(filesFromTransfer(e.dataTransfer));
    }, [addFiles, isSubmitting]);

    const handleKeyDown = useCallback((e: React.KeyboardEvent<HTMLTextAreaElement>) => {
        if (isImeEnter(e)) return; // Enter confirming an IME candidate must not send
        if (shouldRecallLast(e, message, lastUserText)) {
            e.preventDefault();
            setMessage(lastUserText);
            return;
        }
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            handleSubmit(e as unknown as React.FormEvent<HTMLFormElement>);
        }
    }, [handleSubmit, message, lastUserText]);

    // Auto-resize textarea based on content
    const adjustTextareaHeight = useCallback(() => {
        const textarea = textareaRef.current;
        if (!textarea) return;

        // Use double requestAnimationFrame to ensure DOM has fully updated
        requestAnimationFrame(() => {
            requestAnimationFrame(() => {
                if (!textarea) return;
                
                // Store current min-height to restore later
                const currentMinHeight = textarea.style.minHeight;
                
                // Reset height to get accurate scrollHeight measurement
                // Use a very small value instead of 0 to avoid layout issues
                textarea.style.height = '1px';
                textarea.style.minHeight = '0';
                textarea.style.overflowY = 'hidden';
                
                // Force a reflow to ensure accurate measurement
                void textarea.offsetHeight;
                
                // Get the scrollHeight (this is the natural height of the content including padding)
                const scrollHeight = textarea.scrollHeight;
                
                // Restore min-height
                textarea.style.minHeight = currentMinHeight || '';
                
                setDraftOverflows(applyComposerHeight(textarea, scrollHeight, MIN_HEIGHT));
            });
        });
    }, []);

    // Adjust height when message changes
    useEffect(() => {
        if (!textareaRef.current) return;
        
        // If message is empty, reset to min height immediately
        if (!message) {
            const textarea = textareaRef.current;
            textarea.style.height = `${MIN_HEIGHT}px`;
            textarea.style.overflowY = 'hidden';
            setDraftOverflows(false);
            return;
        }
        
        // Otherwise, adjust height based on content
        adjustTextareaHeight();
    }, [message, adjustTextareaHeight]);

    if (!agentName) {
        return null;
    }

    // 'connecting'/'live' default to the prominent full-viewport overlay —
    // this is the "just started a call" moment where a takeover view matters
    // most. 'error'/'ended' are terminal/transient and stay on the compact
    // bar below (a full-screen takeover for an error is overkill). Minimizing
    // the overlay also falls back to the compact bar without ending the call.
    if ((voiceCall.status === 'connecting' || voiceCall.status === 'live') && !isVoiceOverlayMinimized) {
        return (
            <VoiceCallOverlay
                voiceCall={voiceCall}
                agentName={agentName}
                onEndCall={handleEndVoiceCall}
                onStartCall={handleStartVoiceCall}
                onMinimize={() => setIsVoiceOverlayMinimized(true)}
            />
        );
    }

    if (voiceCall.status !== 'idle') {
        const statusLabel =
            voiceCall.status === 'connecting'
                ? 'Connecting…'
                : voiceCall.status === 'live'
                    ? (voiceCall.isMuted ? 'Muted' : 'Live')
                    : voiceCall.status === 'error'
                        ? (voiceCall.error || 'Call error')
                        : 'Call ended';

        return (
            <div className="mx-auto w-full max-w-chat-wide flex-none px-[26px] pb-4 animate-drop motion-reduce:animate-none">
                <div
                    key={voiceCall.status}
                    className="flex items-center gap-2.5 rounded-chat-bubble border border-input bg-panel px-[13px] py-[11px] transition-colors duration-300 animate-drop motion-reduce:animate-none"
                >
                    {/* Orb: glows/pulses while the agent's audio is live and unmuted,
                        a subtler idle pulse while connecting, and a static muted/idle
                        look otherwise — mirrors the loading-state visual language in
                        MessageLoadingState.tsx (icon + shimmer) at a glance-able size. */}
                    <span className="relative flex size-7 shrink-0 items-center justify-center">
                        {voiceCall.status === 'live' && !voiceCall.isMuted && (
                            <span className="absolute inset-0 rounded-full bg-destructive/40 animate-ping motion-reduce:animate-none" />
                        )}
                        <span
                            className={cn(
                                "relative rounded-full transition-all duration-300 ease-out",
                                voiceCall.status === 'live' && !voiceCall.isMuted && "size-3.5 bg-destructive shadow-md",
                                voiceCall.status === 'live' && voiceCall.isMuted && "size-2.5 bg-steel-soft opacity-70",
                                voiceCall.status === 'connecting' && "size-2.5 bg-steel-soft animate-pulse motion-reduce:animate-none",
                                (voiceCall.status === 'error' || voiceCall.status === 'ended') && "size-2 bg-steel-soft"
                            )}
                        />
                    </span>
                    <span className="flex-1 text-ui-text truncate">{statusLabel}</span>
                    {voiceCall.status === 'live' && (
                        <button
                            type="button"
                            onClick={voiceCall.isMuted ? voiceCall.unmute : voiceCall.mute}
                            className="shrink-0 text-steel hover:text-ink"
                            aria-label={voiceCall.isMuted ? "Unmute microphone" : "Mute microphone"}
                            title={voiceCall.isMuted ? "Unmute microphone" : "Mute microphone"}
                        >
                            {voiceCall.isMuted ? <MicOff className="size-[17px]" /> : <Mic className="size-[17px]" />}
                        </button>
                    )}
                    {(voiceCall.status === 'live' || voiceCall.status === 'connecting') && (
                        <Button
                            type="button"
                            onClick={handleEndVoiceCall}
                            className="shrink-0 !h-[26px] !w-[26px] !p-0 rounded-chat-send bg-destructive hover:bg-destructive/90 text-destructive-foreground"
                            aria-label="End call"
                            title="End call"
                        >
                            <PhoneOff className="size-3.5" />
                        </Button>
                    )}
                    {showVoice && (voiceCall.status === 'error' || voiceCall.status === 'ended') && (
                        <Button
                            type="button"
                            onClick={handleStartVoiceCall}
                            className="shrink-0 !h-[26px] !w-[26px] !p-0 rounded-chat-send bg-ink hover:bg-ink/90 text-paper"
                            aria-label="Talk to this agent"
                            title="Talk to this agent"
                        >
                            <Phone className="size-3.5" />
                        </Button>
                    )}
                </div>
            </div>
        );
    }

    return (
        <div className={cn("mx-auto w-full max-w-chat-wide flex-none pb-4 animate-drop motion-reduce:animate-none", artifactPaneOpen ? "px-[22px]" : "px-[26px]")}>
            {desktopFailure && (
                <DesktopRunBanner
                    error={desktopFailure.error}
                    agentName={agentName}
                    busy={desktopBannerBusy || isSubmitting}
                    note={desktopBannerNote}
                    onRetry={() => void handleDesktopRetry()}
                    onRebind={() => void handleDesktopRebind()}
                    onDismiss={() => {
                        setDesktopFailure(null);
                        setDesktopBannerNote(null);
                    }}
                />
            )}
            {failedRecording && (
                <FailedRecordingBanner
                    busy={isSubmitting}
                    onRetry={handleRetryRecording}
                    onDiscard={() => setFailedRecording(null)}
                />
            )}
            <form ref={formRef} onSubmit={handleSubmit}>
                <div
                    onDragOver={handleDragOver}
                    onDragLeave={handleDragLeave}
                    onDrop={handleDrop}
                    data-testid="composer-dropzone"
                    className={cn(
                    "rounded-chat-bubble border border-input bg-panel",
                    dragActive && "border-dashed border-ink bg-muted/40",
                    artifactPaneOpen && "px-[12px] py-[10px]"
                )}>
                    {!voiceOnly && <SourceMention textareaRef={textareaRef} value={message} onChange={setMessage} sources={knownSources} />}
                    {!voiceOnly && <textarea
                        ref={textareaRef}
                        data-chat-composer
                        value={message}
                        onChange={(e) => {
                            setMessage(e.target.value);
                            // Height adjustment is handled in useEffect
                        }}
                        rows={2}
                        onKeyDown={handleKeyDown}
                        onPaste={handlePaste}
                        placeholder="Write a message…"
                        className={cn(
                            "flex w-full min-h-[60px] max-h-[200px] resize-none rounded bg-transparent text-ui-text placeholder:text-steel-soft border-none shadow-none outline-none focus-visible:outline-none focus-visible:ring-0 disabled:cursor-not-allowed disabled:opacity-50",
                            artifactPaneOpen ? "p-0" : "px-[13px] pb-1 pt-[11px]"
                        )}
                        style={{
                            height: `${MIN_HEIGHT}px`
                        }}
                        aria-describedby={draftOverflows ? 'chat-composer-scroll-cue' : undefined}
                        disabled={isSubmitting}
                    />}
                    {!voiceOnly && draftOverflows && <ComposerScrollCue />}
                    {hasPending && (
                        <div className="flex w-full flex-col gap-1.5 px-3 pt-2" data-testid="pending-files">
                            {pendingFiles.map((f) => (
                                <ChatAttachmentCard
                                    key={f.id}
                                    name={f.name}
                                    file={f.file}
                                    status={f.status}
                                    error={f.error}
                                    onRemove={() => removePending(f.id)}
                                    onRetry={f.status === 'error' ? () => retryPending(f.id) : undefined}
                                />
                            ))}
                        </div>
                    )}
                    <div
                        className={cn(
                            "flex min-w-0 items-center",
                            artifactPaneOpen ? "gap-1.5 pt-1.5" : "gap-2.5 px-2.5 pb-2 pt-1.5"
                        )}
                        data-testid="composer-controls"
                    >
                            {allowFileUpload && (
                                <>
                                    <input
                                        ref={fileInputRef}
                                        type="file"
                                        accept={acceptFor(uploadCaps)}
                                        multiple
                                        className="hidden"
                                        onChange={handleFileSelected}
                                        disabled={isSubmitting || pendingFiles.length >= MAX_ATTACHMENTS}
                                    />
                                    <button
                                        type="button"
                                        className="shrink-0 text-steel disabled:pointer-events-none disabled:opacity-50"
                                        disabled={isSubmitting || pendingFiles.length >= MAX_ATTACHMENTS}
                                        onClick={() => fileInputRef.current?.click()}
                                        aria-label="Attach file"
                                    >
                                        <Plus className="size-[17px]" />
                                    </button>
                                </>
                            )}
                            <ToolsToggle
                                toolsEnabled={toolsEnabled}
                                onToggle={() => void toggleTools()}
                                disabled={isSubmitting}
                            />
                            <span className="flex-1" />
                            {/* The model is named once, in the chat header (also in the compact pane layout). */}
                            {showVoice && (voiceOnly || !message.trim()) && !hasPending && (
                                <SpeechInput
                                    onTranscriptionChange={handleTranscriptionChange}
                                    onAudioRecorded={handleAudioRecorded}
                                    onError={(err) => toast.error(micErrorMessage(err))}
                                    preferServerStt={true}
                                    disabled={isSubmitting}
                                    size="icon"
                                    // The box stays (a 17px hit target is too small
                                    // to tap); it is transparent when idle so the
                                    // control reads as the bare glyph spec 28.1 draws.
                                    className="shrink-0"
                                />
                            )}
                            {!showVoice && !message.trim() && !hasPending && (
                                // Voice is the agent's switch (Voice calls): keep the control visible but off, and say how to turn it on.
                                // The disabled button cannot take focus, so the focusable wrapper carries the Tooltip (keyboard + touch).
                                <TooltipProvider delayDuration={150}>
                                <Tooltip>
                                    <TooltipTrigger asChild>
                                        <span
                                            tabIndex={0}
                                            role="button"
                                            aria-disabled="true"
                                            aria-label="Voice input is off for this agent"
                                            data-testid="voice-off-hint-trigger"
                                            className="inline-flex shrink-0 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                                        >
                                            <Button
                                                type="button"
                                                variant="ghost"
                                                size="icon"
                                                disabled
                                                tabIndex={-1}
                                                aria-hidden="true"
                                                className="bg-transparent text-steel hover:bg-transparent"
                                            >
                                                <Mic className="size-[17px]" />
                                            </Button>
                                        </span>
                                    </TooltipTrigger>
                                    <TooltipContent>{VOICE_OFF_HINT}</TooltipContent>
                                </Tooltip>
                                </TooltipProvider>
                            )}
                            {showVoice && (voiceOnly || !message.trim()) && !hasPending && voiceCall.status === 'idle' && (
                                <Button
                                    type="button"
                                    variant="ghost"
                                    size="icon"
                                    onClick={handleStartVoiceCall}
                                    disabled={isSubmitting}
                                    className="shrink-0 bg-transparent text-steel hover:bg-transparent hover:text-ink"
                                    aria-label="Talk to this agent"
                                    title="Talk to this agent"
                                >
                                    <Phone className="size-[17px]" />
                                </Button>
                            )}
                            {canStop ? (
                                <Button
                                    type="button"
                                    onClick={handleStop}
                                    className="shrink-0 !h-[26px] !w-[26px] !p-0 rounded-chat-send bg-ink hover:bg-ink/90 text-paper"
                                    aria-label="Stop generating response"
                                >
                                    <Square className="size-3.5" fill="currentColor" />
                                </Button>
                            ) : (voiceOnly && !hasPending) ? null : (
                                <Button
                                    type="submit"
                                    disabled={
                                        uploading ||
                                        ((!message.trim() && !pendingFiles.some((f) => f.status === 'ready' && f.fileId)) ||
                                            isSubmitting)
                                    }
                                    className="shrink-0 !h-[26px] !w-[26px] !p-0 rounded-chat-send bg-ink hover:bg-ink/90 text-paper"
                                    aria-label="Send message"
                                >
                                    <ArrowUp className="size-[15px]" />
                                </Button>
                            )}
                        </div>
                </div>
            </form>
            {!artifactPaneOpen && (
                <div className="mt-[7px] text-center text-meta text-steel-soft">
                    AI output can be inaccurate. Double check important info.
                </div>
            )}
        </div>
    );
});
