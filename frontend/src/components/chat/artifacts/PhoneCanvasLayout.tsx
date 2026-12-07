/**
 * PhoneCanvasLayout - phone arrangement for chat plus DeskAI canvas.
 *
 * Chat and its docked composer come first in the DOM and on screen. The canvas
 * sits below. A visible Chat / Canvas switch changes which of the two gets the
 * height, and while chat is showing, a shortcut bar under it opens the canvas.
 * Both regions stay mounted so a half-typed message survives switching.
 */
import type { ReactNode } from 'react';
import { ChevronRight } from 'lucide-react';
import { cn } from '@/lib/utils';
import { FOCUS_INSET } from './deskai/DeskAiArtifactView';

export type PhoneCanvasView = 'chat' | 'canvas';

export function PhoneCanvasLayout({
  chat,
  canvas,
  canvasTitle,
  view,
  onViewChange,
}: {
  chat: ReactNode;
  /** Null when no canvas item is open: only chat renders. */
  canvas: ReactNode | null;
  canvasTitle?: string;
  view: PhoneCanvasView;
  onViewChange: (view: PhoneCanvasView) => void;
}) {
  if (!canvas) return <div className="flex h-full min-h-0 flex-col">{chat}</div>;
  const tab = (id: PhoneCanvasView, label: string) => (
    <button
      type="button"
      aria-pressed={view === id}
      onClick={() => onViewChange(id)}
      className={cn(
        'min-h-11 flex-1 rounded px-3 text-ui-text font-medium',
        FOCUS_INSET,
        view === id ? 'bg-muted text-ink' : 'text-steel hover:text-ink'
      )}
    >
      {label}
    </button>
  );
  return (
    <div className="flex h-full min-h-0 flex-col bg-paper" data-testid="phone-canvas-layout" data-view={view}>
      <div role="group" aria-label="Show chat or canvas" className="flex flex-none gap-1 border-b border-line p-1">
        {tab('chat', 'Chat')}
        {tab('canvas', 'Canvas')}
      </div>
      <div className={cn('min-h-0 flex-col', view === 'chat' ? 'flex flex-1' : 'hidden')} data-testid="phone-chat-region">
        {chat}
      </div>
      {view === 'chat' && (
        <button
          type="button"
          onClick={() => onViewChange('canvas')}
          className={cn(
            'flex min-h-11 flex-none items-center justify-between gap-2 border-t border-line bg-card px-4 text-left text-ui-text text-ink',
            FOCUS_INSET
          )}
        >
          <span className="min-w-0 truncate">
            <span className="text-steel">Canvas: </span>
            {canvasTitle || 'Open item'}
          </span>
          <span className="inline-flex flex-none items-center gap-1 text-primary">
            Open canvas <ChevronRight aria-hidden="true" className="size-4" />
          </span>
        </button>
      )}
      <div className={cn('min-h-0', view === 'canvas' ? 'flex-1' : 'hidden')} data-testid="phone-canvas-region">
        {canvas}
      </div>
    </div>
  );
}
