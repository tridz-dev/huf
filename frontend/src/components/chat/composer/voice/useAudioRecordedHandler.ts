import { useCallback, type Dispatch, type MutableRefObject, type SetStateAction } from 'react';
import { toast } from 'sonner';
import { transcribeAudio, type TranscribeAudioResponse } from '@/services/chatApi';
import { cacheAgentNameForChat } from '../../useChatAgentIdentity';
import { releaseCreatingConversation } from '../guards/sendGuard';
import type { LoadingType } from '../../ChatInput';
import type { MessageType } from '../../types';

interface AudioRecordedDeps {
    agentName: string;
    chatId: string | null;
    onConversationCreated?: (conversationId: string, agentName?: string) => void;
    onStatusChange: (status: 'submitted' | 'streaming' | 'ready' | 'error') => void;
    onLoadingTypeChange?: (type: LoadingType) => void;
    isCreatingConversationRef: MutableRefObject<boolean>;
    newlyCreatedConversationIdRef: MutableRefObject<string | null>;
    setMessages: Dispatch<SetStateAction<MessageType[]>>;
    scrollToBottomAfterPaint?: (smooth?: boolean) => void;
    runAgentAndUpdateAssistant: (params: {
        message: string;
        conversationId: string | undefined;
        assistantMessageId: string;
        updateAssistantContent: (content: string) => void;
        updateAssistantReasoning?: (reasoning: string) => void;
        skipUserMessage?: boolean;
    }) => Promise<{ agentMessageId?: string | null; agentRunId?: string | null; queued?: boolean }>;
    syncAssistantMessageId: (tempId: string, realId: string, content?: string) => void;
    linkUserMessageToRun: (userMessageKey: string, agentRunId: string) => void;
    markAssistantError: (assistantKey: string, errorText: string) => void;
    persistOffForCreated: (conversationId: string) => Promise<void>;
    setFailedRecording: (blob: Blob | null) => void;
    isAudioRecordingFlowRef: MutableRefObject<boolean>;
    runTimedOutRef: MutableRefObject<boolean>;
}

/** Voice note flow: transcribe the recording, show it as a user turn, then run the agent on the transcript. */
export function useAudioRecordedHandler({
    agentName, chatId, onConversationCreated, onStatusChange, onLoadingTypeChange, isCreatingConversationRef,
    newlyCreatedConversationIdRef, setMessages, scrollToBottomAfterPaint, runAgentAndUpdateAssistant,
    syncAssistantMessageId, linkUserMessageToRun, markAssistantError, persistOffForCreated, setFailedRecording,
    isAudioRecordingFlowRef, runTimedOutRef,
}: AudioRecordedDeps) {
    return useCallback(async (blob: Blob): Promise<string> => {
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
    }, [agentName, chatId, onConversationCreated, onStatusChange, onLoadingTypeChange, isCreatingConversationRef, newlyCreatedConversationIdRef, setMessages, scrollToBottomAfterPaint, runAgentAndUpdateAssistant, syncAssistantMessageId, linkUserMessageToRun, markAssistantError, persistOffForCreated, setFailedRecording, isAudioRecordingFlowRef, runTimedOutRef]);
}
