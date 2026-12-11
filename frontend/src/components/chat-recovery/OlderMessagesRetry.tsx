import { useEffect } from 'react';
import { toast } from 'sonner';

interface OlderMessagesRetryProps {
    error: Error | null;
    chatId?: string | null;
    canRetry: boolean;
    loading: boolean;
    onRetry: () => void;
}

export function OlderMessagesRetry({ error, chatId, canRetry, loading, onRetry }: OlderMessagesRetryProps) {
    useEffect(() => {
        if (!error || !chatId) return;
        toast.error('Failed to load messages', {
            description: error.message || 'An error occurred while fetching messages. Please try again.',
            duration: 5000,
        });
    }, [error, chatId]);

    if (!canRetry) return null;

    return (
        <div role="status" className="flex shrink-0 items-center justify-center gap-2 border-b px-4 py-2 text-sm">
            <span>Could not load previous messages.</span>
            <button
                type="button"
                className="underline underline-offset-2 disabled:opacity-50"
                onClick={onRetry}
                disabled={loading}
            >
                {loading ? 'Retrying…' : 'Retry'}
            </button>
        </div>
    );
}
