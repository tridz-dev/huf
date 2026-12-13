import { useCallback, useEffect, useRef, useState } from 'react';
import { PanelLeftOpen } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { useIsMobile } from '@/hooks/use-mobile';
import { ChatRail } from './ChatRail';
import { useDialogFocus } from '@/hooks/dialog/useDialogFocus';
import { useKeyboardShortcut } from '@/lib/shortcuts/useKeyboardShortcut';

export interface ChatShellFrameProps {
  children: React.ReactNode;
  rightPane?: React.ReactNode;
  // Controlled sidebar state, for callers (like ChatPageV2) that need to
  // react to selection changes on top of the shared open/collapsed
  // behaviour - e.g. closing the rail on mobile once a conversation is
  // picked, or wiring a header toggle button. Uncontrolled callers (the
  // placeholder pages) omit these and get sensible defaults on their own.
  sidebarOpen?: boolean;
  onToggleSidebar?: () => void;
}

// Shared shell for every /chat* route: owns the rail's open/collapsed and
// mobile-overlay behaviour so it renders consistently on the conversation
// view (ChatPageV2) and on the Projects/Artifacts/Scheduled placeholder
// pages alike - none of those routes should be a navigation dead-end.
export function ChatShellFrame({
  children,
  rightPane,
  sidebarOpen: controlledSidebarOpen,
  onToggleSidebar: controlledToggleSidebar,
}: ChatShellFrameProps) {
  const isMobile = useIsMobile();
  const [internalSidebarOpen, setInternalSidebarOpen] = useState(true);
  const toggleInternalSidebar = useCallback(() => setInternalSidebarOpen((prev) => !prev), []);

  // Auto-close sidebar on mobile, auto-open on desktop. Only meaningful for
  // the uncontrolled case - controlled callers run this themselves.
  useEffect(() => {
    setInternalSidebarOpen(!isMobile);
  }, [isMobile]);

  const isControlled = controlledSidebarOpen !== undefined;
  const sidebarOpen = isControlled ? controlledSidebarOpen : internalSidebarOpen;
  const toggleSidebar = isControlled ? (controlledToggleSidebar ?? toggleInternalSidebar) : toggleInternalSidebar;

  // Ctrl/Cmd+B toggles the rail (listed under Toggle sidebar in the shortcuts
  // dialog); it must work from the composer too. Esc closes the mobile overlay.
  useKeyboardShortcut({ key: 'b', mod: true }, () => toggleSidebar(), { allowInEditable: true });
  useKeyboardShortcut({ key: 'Escape' }, () => toggleSidebar(), {
    enabled: isMobile && sidebarOpen,
    alwaysAllowKeys: [],
  });

  // Mobile drawer: trap focus inside, return it to the opener on close.
  const drawerRef = useRef<HTMLDivElement>(null);
  useDialogFocus(isMobile && sidebarOpen, drawerRef);

  return (
    <div className="flex h-full overflow-hidden relative">
      <a
        href="#chat-main-content"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById('chat-main-content')?.focus();
        }}
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded-chat-row focus:bg-panel focus:px-3 focus:py-1.5 focus:text-chat-ui focus:text-ink focus:shadow-lg"
      >
        Skip to conversation
      </a>
      {/* Sidebar - overlay on mobile, inline on desktop */}
      {isMobile ? (
        sidebarOpen && (
          <div className="absolute inset-0 z-30 flex">
            <div
              ref={drawerRef}
              role="dialog"
              aria-modal="true"
              aria-label="Conversations"
              className="h-full w-[85%] max-w-[22rem] bg-sidebar shadow-xl"
            >
              <ChatRail onToggleRail={toggleSidebar} className="w-full" />
            </div>
            <button
              type="button"
              tabIndex={-1}
              aria-label="Close conversations"
              data-testid="rail-backdrop"
              onClick={toggleSidebar}
              className="h-full flex-1 bg-black/40"
            />
          </div>
        )
      ) : (
        <div
          className={cn(
            'shrink-0 transition-all duration-200 ease-in-out overflow-hidden',
            sidebarOpen ? 'w-chat-rail' : 'w-0'
          )}
        >
          <ChatRail onToggleRail={toggleSidebar} />
        </div>
      )}

      <div id="chat-main-content" tabIndex={-1} className="flex-1 min-w-0 min-h-0 h-full relative outline-none">
        {/* Uncontrolled callers (the Projects/Artifacts/Scheduled placeholder
            pages) render no header of their own, so there is no "first item
            in the 40px header row" to host the expand control per spec 28.5.
            Controlled callers (ChatPageV2) supply railCollapsed/onExpandRail
            to ChatWindowHeader instead - this floating fallback is only for
            the header-less routes, so a collapsed rail there is never a dead
            end. */}
        {!isMobile && !sidebarOpen && !isControlled && (
          <Button
            variant="ghost"
            size="icon"
            onClick={toggleSidebar}
            className="absolute top-4 left-4 z-20 h-8 w-8 text-steel hover:text-ink"
          >
            <PanelLeftOpen className="h-4 w-4" />
            <span className="sr-only">Open sidebar</span>
          </Button>
        )}

        {children}
      </div>

      {rightPane}
    </div>
  );
}
