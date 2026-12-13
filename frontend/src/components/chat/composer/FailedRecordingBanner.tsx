import { Button } from '@/components/ui/button';

interface Props {
  busy: boolean;
  onRetry: () => void;
  onDiscard: () => void;
}

/** A recording whose transcription failed is kept: send the same take again, or throw it away. */
export function FailedRecordingBanner({ busy, onRetry, onDiscard }: Props) {
  return (
    <div
      role="alert"
      data-testid="failed-recording-banner"
      className="mb-2 flex items-center gap-2 rounded-chat-bubble border border-input bg-panel px-3 py-2 text-micro text-ink"
    >
      <span className="flex-1 min-w-0">Your recording could not be transcribed. It is still saved.</span>
      <Button type="button" size="sm" variant="outline" disabled={busy} onClick={onRetry}>
        Retry
      </Button>
      <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={onDiscard}>
        Discard
      </Button>
    </div>
  );
}
