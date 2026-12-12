import { useCallback } from 'react';
import { toast } from 'sonner';
import { createAgentRunFeedback } from '@/services/chatApi';
import { submitWithStoreRetry } from '../lifecycle/feedbackRetry';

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
