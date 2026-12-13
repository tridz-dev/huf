import { useCallback, useEffect, type Dispatch, type SetStateAction } from 'react';
import { useChatSocket, type ToolCallEvent, type NewAgentMessageEvent, type AgentRunStatusEvent, type ConversationTitleUpdatedEvent } from '@/hooks/useChatSocket';
import { resetClientToolCallTracking } from '@/lib/clientToolDispatcher';
import { useFrontendToolCall } from '../realtime/useFrontendToolCall';
import { useToolConfirmations } from '../confirmation/useToolConfirmations';
import { dispatchConversationTitleUpdated } from '../useConversationTitleFallback';
import { upsertAgentMessageFromSocket, upsertAgentRunStatusFromSocket, upsertToolUpdateFromSocket } from '../chatMessageList.mappers';
import type { ChatMessage } from '@/services/chatApi';
import type { MessageType } from '../types';

interface SocketBindingsArgs {
    chatId: string | null;
    messages: MessageType[];
    setMessages: Dispatch<SetStateAction<MessageType[]>>;
    setConversationTitle: (title: string | null) => void;
    setRunSucceeded: (value: boolean) => void;
    appendConversationItems: (items: ChatMessage[]) => void;
}

/** Wires the chat socket events (tools, messages, run status, title, approvals) into the message state. */
export function useChatSocketBindings({
    chatId,
    messages,
    setMessages,
    setConversationTitle,
    setRunSucceeded,
    appendConversationItems,
}: SocketBindingsArgs) {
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

    return { confirmations, confirmationResolutions, upsertConfirmation, handleApproval, handleConfirmationDecided };
}
