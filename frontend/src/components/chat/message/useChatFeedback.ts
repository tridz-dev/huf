import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import { createAgentRunFeedback, getConversationFeedback } from '@/services/chatApi';
import { submitWithStoreRetry } from '../lifecycle/feedbackRetry';

export type SavedFeedback = Record<string, 'Thumbs Up' | 'Thumbs Down'>;

/** The user's saved feedback for the open conversation, keyed by agent message id. */
export function useSavedFeedback(chatId: string | null): SavedFeedback {
    const [saved, setSaved] = useState<SavedFeedback>({});
    useEffect(() => {
        let cancelled = false;
        setSaved({});
        if (chatId) {
            void getConversationFeedback(chatId).then((map) => {
                if (!cancelled) setSaved(map);
            });
        }
        return () => {
            cancelled = true;
        };
    }, [chatId]);
    return saved;
}

export function useChatFeedback(agentName: string | null | undefined, chatId: string | null) {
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

    return handleFeedback;
}
