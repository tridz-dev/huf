import { useRef, useState } from 'react';
import { useHref } from 'react-router-dom';
import { Activity, RefreshCw, ThumbsDown, ThumbsUp } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Textarea } from '@/components/ui/textarea';
import { OverflowMenu } from '@/components/patterns/OverflowMenu';
import { CopyButton } from './CopyButton';
import { isPersistedMessageId } from './lifecycle/feedbackRetry';

interface MessageActionsProps {
  content: string;
  agentMessageId?: string;
  agentRunId?: string;
  /** Feedback already saved for this answer (restored after a reload). */
  initialFeedback?: 'Thumbs Up' | 'Thumbs Down';
  /** Model that produced the answer, shown in the `model · time` micro line. */
  model?: string;
  /** When the answer was created (ISO or Frappe datetime), shown in the micro line. */
  createdAt?: string;
  /** Resolves to `false` when the feedback could not be saved (the pressed state is then not kept). */
  onFeedback: (
    feedback: 'Thumbs Up' | 'Thumbs Down',
    options?: { agentMessageId?: string; comments?: string }
  ) => void | boolean | Promise<boolean | void>;
  /** Re-runs the user turn that produced this response. Omitted when the source turn is unknown. */
  onRegenerate?: () => void;
  /** True while a turn is already in flight, to prevent overlapping runs. */
  regenerateDisabled?: boolean;
}

/** `3:42 PM` for today, `Dec 12, 3:42 PM` otherwise; empty when the value is not a date. */
export function formatMessageTime(value: string | undefined, now: Date = new Date()): string {
  if (!value) return '';
  const date = new Date(value.includes('T') ? value : value.replace(' ', 'T'));
  if (Number.isNaN(date.getTime())) return '';
  const time = date.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  if (date.toDateString() === now.toDateString()) return time;
  return `${date.toLocaleDateString([], { month: 'short', day: 'numeric' })}, ${time}`;
}

export function MessageActions({
  content,
  agentMessageId,
  agentRunId,
  initialFeedback,
  model,
  createdAt,
  onFeedback,
  onRegenerate,
  regenerateDisabled,
}: MessageActionsProps) {
  const [commentDialogOpen, setCommentDialogOpen] = useState(false);
  const [commentText, setCommentText] = useState('');
  const detailsHref = useHref(`/executions/${agentRunId ?? ''}`);
  // The feedback already saved for this answer, and the one being saved (so a repeat click
  // never posts twice).
  const [sentLocal, setSent] = useState<'Thumbs Up' | 'Thumbs Down' | null>(null);
  const sent = sentLocal ?? initialFeedback ?? null;
  const inFlightRef = useRef(false);
  // Feedback links to the stored answer, so it waits until that message has a real id.
  const canSendFeedback = isPersistedMessageId(agentMessageId);

  const sendFeedback = async (type: 'Thumbs Up' | 'Thumbs Down', comments?: string) => {
    if (sent === type || inFlightRef.current || !canSendFeedback) return;
    inFlightRef.current = true;
    try {
      const ok = await onFeedback(type, comments === undefined ? { agentMessageId } : { agentMessageId, comments });
      if (ok !== false) setSent(type);
    } finally {
      inFlightRef.current = false;
    }
  };

  const handleSubmitComment = () => {
    const trimmed = commentText.trim();
    void sendFeedback('Thumbs Down', trimmed || '');
    setCommentText('');
    setCommentDialogOpen(false);
  };

  const micro = [model, formatMessageTime(createdAt)].filter(Boolean).join(' \u00b7 ');

  return (
    <>
      <div className="flex items-center gap-0.5 text-muted-foreground">
        <CopyButton content={content} className="size-6" />
        {onRegenerate && (
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            className="size-6 text-steel-soft hover:text-ink"
            onClick={onRegenerate}
            disabled={regenerateDisabled}
            aria-label="Regenerate response"
            title="Regenerate response"
          >
            <RefreshCw className="size-[14px]" />
          </Button>
        )}
        <OverflowMenu
          size="icon-sm"
          label="More actions"
          className="size-6 text-steel-soft hover:text-ink"
          items={[
            {
              label: sent === 'Thumbs Up' ? 'Helpful (sent)' : 'Helpful',
              icon: ThumbsUp,
              disabled: sent === 'Thumbs Up' || !canSendFeedback,
              onSelect: () => void sendFeedback('Thumbs Up'),
            },
            {
              label: sent === 'Thumbs Down' ? 'Not helpful (sent)' : 'Not helpful',
              icon: ThumbsDown,
              disabled: sent === 'Thumbs Down' || !canSendFeedback,
              onSelect: () => setCommentDialogOpen(true),
            },
            ...(agentRunId
              ? [{
                  label: 'Run details',
                  icon: Activity,
                  onSelect: () => window.open(detailsHref, '_blank', 'noopener,noreferrer'),
                }]
              : []),
          ]}
        />
        {sent && (
          <span
            role="img"
            aria-label={sent === 'Thumbs Up' ? 'Marked helpful' : 'Marked not helpful'}
            className="inline-flex size-6 items-center justify-center text-ink"
            data-testid="feedback-pressed"
            data-feedback={sent}
          >
            {sent === 'Thumbs Up' ? <ThumbsUp className="size-[14px] fill-current" /> : <ThumbsDown className="size-[14px] fill-current" />}
          </span>
        )}
        {micro && (
          <span className="ml-1.5 truncate font-mono text-micro text-steel-soft" data-testid="message-micro">
            {micro}
          </span>
        )}
      </div>

      <AlertDialog open={commentDialogOpen} onOpenChange={setCommentDialogOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>What went wrong?</AlertDialogTitle>
            <AlertDialogDescription>
              Share a brief comment so we can improve this agent&apos;s behavior.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <div className="space-y-3">
            <Textarea
              placeholder="Describe what was incorrect, missing, or unhelpful..."
              value={commentText}
              onChange={(event) => setCommentText(event.target.value)}
              className="min-h-[120px]"
            />
          </div>
          <AlertDialogFooter>
            <AlertDialogCancel
              onClick={() => {
                setCommentText('');
              }}
            >
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction onClick={handleSubmitComment}>Submit</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

