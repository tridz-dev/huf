import { useEffect, useState } from 'react';
import { Check, ListFilter, Search, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

export const SEARCH_DEBOUNCE_MS = 300;

export interface ChatRailFilterProps {
  /** Debounced values are reported through these. */
  onSearchChange: (search: string) => void;
  agent: string;
  agents: string[];
  onAgentChange: (agent: string) => void;
  className?: string;
}

/** Title search (debounced, backend-side) plus an agent filter. Esc clears whichever is set. */
export function ChatRailFilter({ onSearchChange, agent, agents, onAgentChange, className }: ChatRailFilterProps) {
  const [text, setText] = useState('');

  useEffect(() => {
    const t = setTimeout(() => onSearchChange(text.trim()), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(t);
  }, [text, onSearchChange]);

  const clearAll = () => {
    setText('');
    onSearchChange('');
    onAgentChange('');
  };

  return (
    <div
      role="search"
      className={cn('flex flex-none items-center gap-1 px-2 pb-1.5', className)}
      onKeyDown={(e) => {
        if (e.key === 'Escape' && (text || agent)) {
          e.preventDefault();
          e.stopPropagation();
          clearAll();
        }
      }}
    >
      <label className="relative min-w-0 flex-1">
        <span className="sr-only">Search conversations</span>
        <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-steel-soft" />
        <input
          type="search"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Search chats"
          className="h-chat-row w-full rounded-chat-row bg-chat-row-hover pl-7 pr-2 text-chat-ui text-ink placeholder:text-steel-soft focus:outline-none focus-visible:ring-1 focus-visible:ring-signal"
        />
      </label>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label={agent ? `Agent filter: ${agent}` : 'Filter by agent'}
            className={cn(
              'flex h-chat-row max-w-[7rem] flex-none items-center gap-1 rounded-chat-row px-1.5 text-chat-ui transition-colors hover:bg-chat-row-hover',
              agent ? 'bg-chat-row-selected text-ink' : 'text-steel'
            )}
          >
            <ListFilter className="h-3.5 w-3.5 shrink-0" />
            {agent && <span className="truncate">{agent}</span>}
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="max-h-72 min-w-44 overflow-y-auto">
          <DropdownMenuItem onSelect={() => onAgentChange('')}>
            <Check className={cn('mr-2 h-4 w-4', agent && 'invisible')} />
            All agents
          </DropdownMenuItem>
          {agents.map((a) => (
            <DropdownMenuItem key={a} onSelect={() => onAgentChange(a)}>
              <Check className={cn('mr-2 h-4 w-4', agent !== a && 'invisible')} />
              <span className="truncate">{a}</span>
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
      {(text || agent) && (
        <button
          type="button"
          onClick={clearAll}
          aria-label="Clear search and filter"
          className="flex h-chat-row w-6 flex-none items-center justify-center rounded-chat-row text-steel hover:bg-chat-row-hover hover:text-ink"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}
