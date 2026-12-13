// Trash / Archive view for the chat shell: lists conversations moved out of
// Recents and lets the user restore them or delete them for good.

import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Archive, Trash2, Undo2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { EmptyState } from '@/components/dashboard/views/EmptyState';
import { ChatShellFrame } from '@/components/chat/rail/ChatShellFrame';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { runConversationAction } from '@/components/chat/lifecycle/conversationActions';
import {
  hardDeleteConversation, listConversationsByStatus, setConversationStatus,
} from '@/services/chat/conversationLifecycleApi';
import type { ChatListItem } from '@/services/chatApi';
import { cn } from '@/lib/utils';

type View = 'Trashed' | 'Archived';

export function ChatTrashPage() {
  const [view, setView] = useState<View>('Trashed');
  const [items, setItems] = useState<ChatListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<ChatListItem | null>(null);

  const load = useCallback(async (v: View) => {
    setLoading(true);
    setError(false);
    try {
      setItems(await listConversationsByStatus(v));
    } catch {
      setError(true);
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(view);
  }, [view, load]);

  const restore = async (chat: ChatListItem) => {
    const ok = await runConversationAction(
      () => setConversationStatus(chat.id, 'Active'),
      'Could not restore conversation'
    );
    if (!ok) return;
    setItems((prev) => prev.filter((c) => c.id !== chat.id));
    toast.success('Conversation restored');
  };

  const confirmDelete = async () => {
    const chat = pendingDelete;
    if (!chat) return;
    const ok = await runConversationAction(
      () => hardDeleteConversation(chat.id),
      'Could not delete conversation'
    );
    // Close on success and on failure alike: runConversationAction already toasts the
    // server's message, so a failed delete never leaves the dialog open.
    setPendingDelete(null);
    if (!ok) return;
    setItems((prev) => prev.filter((c) => c.id !== chat.id));
    toast.success('Conversation deleted');
  };

  return (
    <ChatShellFrame>
      <div className="flex h-full w-full flex-col overflow-y-auto">
        <div className="flex items-center justify-between border-b border-line px-6 py-5">
          <h1 className="text-base font-medium text-ink">{view === 'Trashed' ? 'Trash' : 'Archive'}</h1>
          <div role="tablist" className="flex gap-1">
            {(['Trashed', 'Archived'] as const).map((v) => (
              <button
                key={v}
                role="tab"
                aria-selected={view === v}
                onClick={() => setView(v)}
                className={cn(
                  'rounded-chat-row px-2.5 py-1 text-chat-ui transition-colors',
                  view === v ? 'bg-chat-row-selected text-ink' : 'text-steel hover:bg-chat-row-hover'
                )}
              >
                {v === 'Trashed' ? 'Trash' : 'Archived'}
              </button>
            ))}
          </div>
        </div>
        <div className="flex-1 px-6 py-5">
          {loading ? (
            <p className="text-chat-ui text-steel-soft">Loading...</p>
          ) : error ? (
            <p className="text-chat-ui text-destructive">Could not load conversations</p>
          ) : items.length === 0 ? (
            <EmptyState
              headingLevel={2}
              variant="passive"
              icon={view === 'Trashed' ? Trash2 : Archive}
              title={view === 'Trashed' ? 'Trash is empty' : 'Nothing archived'}
              description={view === 'Trashed' ? 'Conversations you move to trash show up here.' : 'Archived conversations show up here.'}
            />
          ) : (
            <ul className="divide-y divide-line">
              {items.map((chat) => (
                <li key={chat.id} className="flex items-center gap-3 py-2" data-testid="trash-row">
                  <span className="min-w-0 flex-1 truncate text-chat-ui text-ink">{chat.title || 'Untitled Chat'}</span>
                  {chat.agent && <span className="flex-none truncate text-micro text-steel-soft">{chat.agent}</span>}
                  <Button size="sm" variant="ghost" aria-label={`Restore ${chat.title || 'Untitled Chat'}`} onClick={() => void restore(chat)}>
                    <Undo2 className="h-4 w-4" />
                    Restore
                  </Button>
                  <Button size="sm" variant="ghost" className="text-destructive" aria-label={`Delete forever ${chat.title || 'Untitled Chat'}`} onClick={() => setPendingDelete(chat)}>
                    <Trash2 className="h-4 w-4" />
                    Delete forever
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
      <AlertDialog open={!!pendingDelete} onOpenChange={(o) => { if (!o) setPendingDelete(null); }}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this conversation forever?</AlertDialogTitle>
            <AlertDialogDescription>
              This cannot be undone. The agent's retention policy must allow permanent deletion.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={(e) => { e.preventDefault(); void confirmDelete(); }}>
              Delete forever
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </ChatShellFrame>
  );
}

export default ChatTrashPage;
