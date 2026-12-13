import { useState } from 'react';
import { toast } from 'sonner';
import { Archive, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { runConversationAction } from '@/components/chat/lifecycle/conversationActions';
import { setConversationStatus } from '@/services/chat/conversationLifecycleApi';
import { CONVERSATION_STATUS_EVENT } from './useConversationGate';

interface Props {
  conversationId: string;
  status: 'Trashed' | 'Archived';
}

/** Shown above the transcript when a trashed or archived conversation is opened by link. */
export function InactiveConversationBanner({ conversationId, status }: Props) {
  const [busy, setBusy] = useState(false);
  const Icon = status === 'Trashed' ? Trash2 : Archive;

  const restore = async () => {
    setBusy(true);
    const ok = await runConversationAction(
      () => setConversationStatus(conversationId, 'Active'),
      'Could not restore conversation'
    );
    setBusy(false);
    if (!ok) return;
    toast.success('Conversation restored');
    window.dispatchEvent(
      new CustomEvent(CONVERSATION_STATUS_EVENT, { detail: { conversationId, status: 'Active' } })
    );
  };

  return (
    <div
      role="status"
      data-testid="inactive-conversation-banner"
      className="flex flex-none items-center gap-2.5 border-b border-line bg-warning-tint px-4 py-2 text-chat-ui text-ink"
    >
      <Icon className="size-4 shrink-0 text-warning" aria-hidden="true" />
      <span className="min-w-0 flex-1">
        {status === 'Trashed' ? 'This conversation is in the trash.' : 'This conversation is archived.'}
      </span>
      <Button size="sm" variant="outline" disabled={busy} onClick={restore}>
        Restore
      </Button>
    </div>
  );
}
