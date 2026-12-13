import { Link } from 'react-router-dom';
import { MessageSquareOff, TriangleAlert } from 'lucide-react';
import { Button } from '@/components/ui/button';

interface Props {
  variant: 'notfound' | 'error';
  onRetry?: () => void;
}

/** In-page replacement for the chat window when the conversation id cannot be opened. */
export function ConversationNotFound({ variant, onRetry }: Props) {
  const Icon = variant === 'notfound' ? MessageSquareOff : TriangleAlert;
  return (
    <div
      role="status"
      data-testid="conversation-not-found"
      className="flex h-full flex-col items-center justify-center gap-3 p-10 text-center"
    >
      <Icon className="size-8 text-steel" aria-hidden="true" />
      <h1 className="text-base font-semibold text-ink">
        {variant === 'notfound' ? 'Conversation not found' : 'Could not load this conversation'}
      </h1>
      <p className="max-w-sm text-sm text-steel">
        {variant === 'notfound'
          ? 'It may have been deleted, or you may not have access to it.'
          : 'Something went wrong while loading it. Check your connection and try again.'}
      </p>
      <div className="flex gap-2">
        {variant === 'error' && onRetry && (
          <Button variant="outline" size="sm" onClick={onRetry}>
            Retry
          </Button>
        )}
        <Button asChild size="sm">
          <Link to="/chat/new">Back to new chat</Link>
        </Button>
      </div>
    </div>
  );
}
