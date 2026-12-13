import { useEffect, useState } from 'react';
import { getConversation, hostFromConversation } from '@/services/chatApi';

/** Title, hosted-desktop device and run-success flag of the open conversation. */
export function useConversationMeta(chatId: string | null) {
    const [conversationTitle, setConversationTitle] = useState<string | null>(null);
    const [runSucceeded, setRunSucceeded] = useState(false);
    const [hostedDeviceId, setHostedDeviceId] = useState<string | null>(null);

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

    return { conversationTitle, setConversationTitle, runSucceeded, setRunSucceeded, hostedDeviceId };
}
