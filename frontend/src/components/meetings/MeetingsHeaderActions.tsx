import { useResourceAccess } from '@/hooks/permissions/useResourceAccess';
import { useState } from 'react';
import { Mic, Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { NewMeetingDialog } from './NewMeetingDialog';
import { useMeetingStart } from './MeetingStartProvider';

/**
 * Quick Start is a single click, zero intermediate screens: it creates the
 * meeting and navigates straight to the recorder, which itself requests
 * mic permission and starts capture on mount. "New meeting with details"
 * is the only path to the optional context dialog (PLAN.md G.1/G.2 item 1).
 */
export function MeetingsHeaderActions() {
  const [dialogOpen, setDialogOpen] = useState(false);
  const { mode, start } = useMeetingStart();
  const { canCreate } = useResourceAccess('meeting');

  if (!canCreate) return null;

  return (
    <div className="flex items-center gap-2">
      <Button variant="outline" size="sm" onClick={() => setDialogOpen(true)} disabled={mode !== null}>
        <Plus className="w-4 h-4 mr-2" />
        New meeting with details
      </Button>
      <Button variant="display" size="sm" onClick={() => void start('quick', {})} disabled={mode !== null}>
        <Mic className="w-4 h-4 mr-2" />
        {mode === 'quick' ? 'Starting...' : 'Quick start'}
      </Button>
      <NewMeetingDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        onStart={async (details) => {
          if (await start('details', details)) setDialogOpen(false);
        }}
        starting={mode !== null}
      />
    </div>
  );
}
