import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ChevronDown, Loader2, Play } from 'lucide-react';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Button } from '@/components/ui/button';
import { WorkSurfaceFrame, type WorkSurfaceTab } from '@/layouts/WorkSurfaceFrame';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { usePermissions } from '@/contexts/PermissionsContext';
import type { PlaygroundMode } from './types';

interface PlaygroundShellProps {
  mode: PlaygroundMode;
  onModeChange: (mode: PlaygroundMode) => void;
  onRun: () => void;
  running: boolean;
  canSaveTemplate: boolean;
  onLoadTemplate: () => void;
  onSaveTemplate: () => void;
  children: ReactNode;
}

const tabs: WorkSurfaceTab[] = [
  { value: 'playground', label: 'Playground' },
  { value: 'compare', label: 'Compare' },
  { value: 'decision', label: 'Decision' },
];

export function PlaygroundShell({
  mode,
  onModeChange,
  onRun,
  running,
  canSaveTemplate,
  onLoadTemplate,
  onSaveTemplate,
  children,
}: PlaygroundShellProps) {
  const { hasCapability } = usePermissions();
  const visibleTabs = hasCapability('decision.run') ? tabs : tabs.filter((t) => t.value !== 'decision');
  const actions = (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="sm" className="gap-1.5">
            Templates
            <ChevronDown className="h-3.5 w-3.5" strokeWidth={1.8} />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-56">
          <DropdownMenuItem onSelect={onLoadTemplate}>Load template…</DropdownMenuItem>
          <DropdownMenuItem onSelect={onSaveTemplate} disabled={!canSaveTemplate}>
            Save current as template
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem asChild>
            <Link to="/prompts">Manage templates</Link>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <Button type="button" onClick={onRun} disabled={running} className="gap-2">
        {running ? 'Running' : mode === 'compare' ? 'Run both' : 'Run'}
        {running ? (
          <Loader2 className="h-3 w-3 animate-spin" />
        ) : (
          <Play className="h-3 w-3 fill-current" />
        )}
      </Button>
    </>
  );

  return (
    <WorkSurfaceFrame title="Playground" actions={actions}>
      {/* The tab row lives here (not in the frame) so every trigger has a real
          panel to point at: aria-controls must resolve to an element. */}
      <Tabs
        value={mode}
        onValueChange={(value) => onModeChange(value as PlaygroundMode)}
        className="flex h-full min-h-0 flex-col"
      >
        <TabsList className="bg-paper px-5">
          {visibleTabs.map((tab) => (
            <TabsTrigger key={tab.value} value={tab.value} className="pb-3 pt-3">
              {tab.label}
            </TabsTrigger>
          ))}
        </TabsList>
        {visibleTabs.map((tab) => (
          <TabsContent
            key={tab.value}
            value={tab.value}
            forceMount
            className="mt-0 min-h-0 flex-1 overflow-hidden data-[state=inactive]:hidden"
          >
            {tab.value === mode ? children : null}
          </TabsContent>
        ))}
      </Tabs>
    </WorkSurfaceFrame>
  );
}
