import { NavLink } from 'react-router-dom';
import { Plus, Folder, ArrowLeft } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { ChatRailScope } from './chatRailScope';

// Rail navigation: Hub row sits above the items as the way back out of the chat shell.
// Two rows below it, each 26px tall, with a 13px label and a 15px icon. Geometry from
// spec section 28. Artifacts and Scheduled have no rail row until their pages have real content
// (the routes still resolve); Trash lives in the footer menu.
const NAV_ITEMS = [
  { label: 'New',       to: '/chat/new',       icon: Plus,     emphasis: true },
  { label: 'Projects',  to: '/chat/projects',  icon: Folder,   emphasis: false },
] as const;

const NAV_ROW_CLASS =
  'flex h-chat-row items-center gap-[9px] rounded-chat-row px-2 text-chat-ui text-ink transition-colors';

export interface ChatRailNavProps {
  className?: string;
  /** Global by default. Pass a project scope to switch to the project-scoped rail header. */
  scope?: ChatRailScope;
}

export function ChatRailNav({ className, scope = { kind: 'global' } }: ChatRailNavProps) {
  if (scope.kind === 'project') {
    return (
      <nav className={cn('flex flex-none flex-col px-2 pb-2', className)}>
        <NavLink
          to="/chat/new"
          className="flex h-chat-row items-center gap-[9px] rounded-chat-row px-2 text-chat-ui text-steel transition-colors hover:bg-chat-row-hover"
        >
          <ArrowLeft className="h-[15px] w-[15px] shrink-0" />
          All chats
        </NavLink>
        <div className="mx-2 my-[5px] h-px bg-line" />
        <NavLink
          to={`/chat/projects/${scope.projectId}`}
          className={({ isActive }) =>
            cn(NAV_ROW_CLASS, 'font-medium', isActive ? 'bg-chat-row-selected' : 'hover:bg-chat-row-hover')
          }
        >
          <Folder className="h-[15px] w-[15px] shrink-0 text-steel" />
          <span className="truncate">{scope.projectName}</span>
        </NavLink>
        {scope.archived ? (
          <span
            aria-disabled="true"
            title="This project is archived"
            className={cn(NAV_ROW_CLASS, 'cursor-not-allowed font-medium opacity-50')}
          >
            <Plus className="h-[15px] w-[15px] shrink-0 text-steel" />
            New chat
          </span>
        ) : (
          <NavLink
            to={`/chat/new?project=${encodeURIComponent(scope.projectId)}`}
            end
            className={({ isActive }) =>
              cn(NAV_ROW_CLASS, 'font-medium', isActive ? 'bg-chat-row-selected' : 'hover:bg-chat-row-hover')
            }
          >
            <Plus className="h-[15px] w-[15px] shrink-0 text-steel" />
            New chat
          </NavLink>
        )}
      </nav>
    );
  }

  return (
    <nav className={cn('flex flex-none flex-col px-2 pb-2', className)}>
      <NavLink
        to="/"
        className="flex h-chat-row items-center gap-[9px] rounded-chat-row px-2 text-chat-ui text-steel transition-colors hover:bg-chat-row-hover"
      >
        <ArrowLeft className="h-[15px] w-[15px] shrink-0" />
        Hub
      </NavLink>
      <div className="mx-2 my-[5px] h-px bg-line" />
      {NAV_ITEMS.map(({ label, to, icon: Icon, emphasis }) => (
        <NavLink
          key={to}
          to={to}
          end
          className={({ isActive }) =>
            cn(NAV_ROW_CLASS, emphasis && 'font-medium', isActive ? 'bg-chat-row-selected' : 'hover:bg-chat-row-hover')
          }
        >
          <Icon className="h-[15px] w-[15px] shrink-0 text-steel" />
          {label}
        </NavLink>
      ))}
    </nav>
  );
}
