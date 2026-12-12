import { Wrench } from 'lucide-react';
import { cn } from '@/lib/utils';

interface ToolsToggleProps {
  toolsEnabled: boolean;
  onToggle: () => void;
  disabled?: boolean;
  compact?: boolean;
}

/**
 * Composer control for the per-conversation tools switch. Tools on is the
 * quiet default (icon only); off shows a visible "Tools off" chip.
 */
export function ToolsToggle({ toolsEnabled, onToggle, disabled, compact }: ToolsToggleProps) {
  return (
    <button
      type="button"
      onClick={onToggle}
      disabled={disabled}
      aria-pressed={!toolsEnabled}
      aria-label={toolsEnabled ? 'Turn tools off for this chat' : 'Turn tools on for this chat'}
      title={toolsEnabled ? 'Tools are on. Click to turn off for this chat.' : 'Tools are off for this chat. Click to turn on.'}
      data-testid="composer-tools-toggle"
      data-tools-enabled={toolsEnabled ? 'true' : 'false'}
      className={cn(
        'inline-flex shrink-0 items-center gap-1 text-steel transition-colors hover:text-ink disabled:pointer-events-none disabled:opacity-50',
        !toolsEnabled && 'rounded-full border border-input bg-paper px-2 py-0.5 text-[11px] text-ink',
      )}
    >
      <Wrench className={compact ? 'size-[15px]' : 'size-[16px]'} aria-hidden />
      {!toolsEnabled && <span data-testid="composer-tools-off-chip">Tools off</span>}
    </button>
  );
}
