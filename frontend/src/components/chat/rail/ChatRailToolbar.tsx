import { NavLink } from 'react-router-dom';
import { ArrowLeft, PanelLeft } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { ChatRailScope } from './chatRailScope';

// One 40px row: Hub (the way back out of the chat shell) on the left, the rail collapse button on
// the right. Project-scoped rails have their own "All chats" back link in the nav, so no Hub there.
export interface ChatRailToolbarProps {
  onToggleRail: () => void;
  className?: string;
  scope?: ChatRailScope;
}

export function ChatRailToolbar({ onToggleRail, className, scope = { kind: 'global' } }: ChatRailToolbarProps) {
  return (
    <div className={cn('flex h-chat-header flex-none items-center gap-2.5 px-3', className)}>
      {scope.kind === 'global' && (
        <NavLink
          to="/"
          className="flex h-chat-row min-w-0 flex-1 items-center gap-[9px] rounded-chat-row px-2 text-chat-ui text-steel transition-colors hover:bg-chat-row-hover"
        >
          <ArrowLeft className="h-[15px] w-[15px] shrink-0" />
          Hub
        </NavLink>
      )}
      {scope.kind !== 'global' && <div className="flex-1" />}
      <button
        type="button"
        onClick={onToggleRail}
        className="flex h-6 w-6 flex-none items-center justify-center rounded-chat-row text-steel transition-colors hover:bg-chat-row-hover hover:text-ink"
      >
        <PanelLeft className="h-4 w-4" />
        <span className="sr-only">Collapse conversation rail</span>
      </button>
    </div>
  );
}
