import { toast } from 'sonner';
import { runConversationAction, TARGET_STATUS, type LifecycleAction } from '../lifecycle/conversationActions';
import { setConversationStatus, type ConversationStatus } from '@/services/chat/conversationLifecycleApi';
import { CONVERSATION_STATUS_EVENT } from './statusEvent';

function announce(conversationId: string, status: string) {
  window.dispatchEvent(new CustomEvent(CONVERSATION_STATUS_EVENT, { detail: { conversationId, status } }));
}

/**
 * Archive / trash / restore from the header menu. Same server call, error
 * toast and Undo as the rail row menu (ConversationMenu); the rail refreshes
 * and leaves the chat through the status-changed event.
 */
export async function changeConversationStatus(
  conversationId: string,
  action: Exclude<LifecycleAction, 'delete'>,
  previous: ConversationStatus
): Promise<boolean> {
  const target = TARGET_STATUS[action];
  const ok = await runConversationAction(
    () => setConversationStatus(conversationId, target),
    action === 'restore'
      ? 'Could not restore conversation'
      : action === 'archive'
        ? 'Could not archive conversation'
        : 'Could not move conversation to trash'
  );
  if (!ok) return false;
  announce(conversationId, target);
  if (action === 'restore') {
    toast.success('Conversation restored');
  } else {
    toast(action === 'archive' ? 'Conversation archived' : 'Conversation moved to trash', {
      action: {
        label: 'Undo',
        onClick: () => {
          void runConversationAction(() => setConversationStatus(conversationId, previous), 'Could not undo').then(
            (undone) => {
              if (undone) announce(conversationId, previous);
            }
          );
        },
      },
    });
  }
  return true;
}
