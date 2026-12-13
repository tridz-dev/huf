import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { MessageSquare, MessagesSquare } from 'lucide-react';
import { ChatShellFrame } from '@/components/chat/rail/ChatShellFrame';
import { ProjectHeader, isArchivedProject } from '@/components/chat/projects/ProjectHeader';
import { isMissingOrForbidden } from '@/components/chat/shell/conversationGate';
import { Button } from '@/components/ui/button';
import { ErrorState } from '@/components/ui/resource-state';
import { EmptyState } from '@/components/dashboard/views/EmptyState';
import { Skeleton } from '@/components/ui/skeleton';
import { getProject, type HufProject } from '@/services/projectApi';
import { useChatList } from '@/components/chat/useChatList';
import { cn } from '@/lib/utils';

// Project landing page (main area, not a chat screen itself). Spec: the
// project's conversations render as one flat chronological list with a
// subtle Agent chip per row - explicitly NOT grouped/accordioned by Agent.
export default function ChatProjectPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();

  const [project, setProject] = useState<HufProject | null>(null);
  const [projectLoading, setProjectLoading] = useState(true);
  const [projectState, setProjectState] = useState<'ok' | 'notfound' | 'error'>('ok');
  const [reloadNonce, setReloadNonce] = useState(0);

  useEffect(() => {
    let cancelled = false;
    if (!projectId) return;

    setProjectLoading(true);
    setProjectState('ok');
    getProject(projectId)
      .then((result) => {
        if (cancelled) return;
        setProject(result ?? null);
        if (!result) setProjectState('notfound');
      })
      .catch((error) => {
        if (cancelled) return;
        setProject(null);
        setProjectState(isMissingOrForbidden(error) ? 'notfound' : 'error');
      })
      .finally(() => {
        if (!cancelled) setProjectLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [projectId, reloadNonce]);

  const archived = isArchivedProject(project);

  const { chats, initialLoading, loadingMore, hasMore, error, sentinelRef, refresh } = useChatList({
    enabled: projectState === 'ok',
    project: projectId,
  });

  function handleNewChat() {
    navigate(`/chat/new?project=${encodeURIComponent(projectId ?? '')}`);
  }

  if (!projectLoading && projectState !== 'ok') {
    return (
      <ChatShellFrame>
        <div className="flex h-full w-full flex-col items-center justify-center gap-3 p-10 text-center">
          {projectState === 'notfound' ? (
            <>
              <h1 className="text-base font-semibold text-ink">Project not found</h1>
              <p className="max-w-sm text-chat-ui text-steel">
                It may have been deleted, or you may not have access to it.
              </p>
              <Button asChild size="sm">
                <Link to="/chat/projects">Back to projects</Link>
              </Button>
            </>
          ) : (
            <ErrorState
              title="Could not load this project"
              error="Check your connection and try again."
              onRetry={() => setReloadNonce((n) => n + 1)}
            />
          )}
        </div>
      </ChatShellFrame>
    );
  }

  return (
    <ChatShellFrame>
      <div className="flex h-full w-full flex-col overflow-hidden">
        <ProjectHeader project={project} loading={projectLoading} onNewChat={handleNewChat} />

        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="px-6 py-4 text-meta font-medium tracking-wide text-steel-soft">
            RECENT CHATS
          </div>

          {error ? (
            <ErrorState title="Could not load conversations" onRetry={() => refresh()} />
          ) : initialLoading ? (
            <div className="space-y-1 px-4">
              {Array.from({ length: 5 }).map((_, i) => (
                <div key={`project-chat-skel-${i}`} className="flex items-center gap-3 px-2 py-2.5">
                  <Skeleton className="h-4 w-4 rounded" />
                  <Skeleton className="h-4 w-1/3" />
                </div>
              ))}
            </div>
          ) : chats.length === 0 ? (
            <EmptyState
              headingLevel={2}
              variant="create"
              icon={MessagesSquare}
              title="No conversations yet."
              description="Chats you start in this project will show up here."
              action={archived ? undefined : { label: 'Start a chat', onClick: handleNewChat }}
            />
          ) : (
            <div className="px-4 pb-4">
              {chats.map((chat) => (
                <button
                  key={chat.id}
                  type="button"
                  onClick={() => navigate(`/chat/${chat.id}`)}
                  className={cn(
                    'group flex w-full items-center gap-3 rounded-chat-row px-2 py-2.5 text-left text-chat-ui transition-colors hover:bg-chat-row-hover'
                  )}
                >
                  <MessageSquare className="h-[15px] w-[15px] shrink-0 text-steel-soft" />
                  <span className="min-w-0 flex-1 truncate text-ink">{chat.title || 'Untitled Chat'}</span>
                  {chat.agent && (
                    <span className="shrink-0 rounded-full bg-paper-deep px-2 py-0.5 text-meta text-steel">
                      {chat.agent}
                    </span>
                  )}
                </button>
              ))}
              {hasMore && <div ref={sentinelRef} className="h-2 w-full opacity-0" aria-hidden="true" />}
              {loadingMore && (
                <div className="px-2 py-2 text-meta text-steel-soft">Loading more…</div>
              )}
            </div>
          )}
        </div>
      </div>
    </ChatShellFrame>
  );
}
