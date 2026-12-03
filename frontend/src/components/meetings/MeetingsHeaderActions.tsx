import { useResourceAccess } from '@/hooks/permissions/useResourceAccess';
import { useRef, useState } from 'react';
import { Mic, Plus } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { NewMeetingDialog } from './NewMeetingDialog';
import { beginMeetingRecording } from '@/services/meetingApi';

/**
 * Quick Start is a single click, zero intermediate screens: it creates the
 * meeting and navigates straight to the recorder, which itself requests
 * mic permission and starts capture on mount. "New meeting with details"
 * is the only path to the optional context dialog (PLAN.md G.1/G.2 item 1).
 */
export function MeetingsHeaderActions() {
  const navigate = useNavigate();
  const [dialogOpen, setDialogOpen] = useState(false);
  const [startMode, setStartMode] = useState<'quick' | 'details' | null>(null);
  const startPending = useRef(false);
  const { canCreate } = useResourceAccess('meeting');

  const beginRecording = async (
    mode: 'quick' | 'details',
    details: { title?: string; description?: string; participants?: string },
  ) => {
    if (startPending.current) return;
    startPending.current = true;
    setStartMode(mode);
    try {
      const { meeting_name: meetingName } = await beginMeetingRecording(details);
      navigate(`/meetings/${meetingName}/record`);
      if (mode === 'details') setDialogOpen(false);
    } catch (error) {
      toast.error('Could not start recording', {
        description: error instanceof Error ? error.message : 'An unexpected error occurred.',
      });
    } finally {
      startPending.current = false;
      setStartMode(null);
    }
  };

  if (!canCreate) return null;

  return (
    <div className="flex items-center gap-2">
      <Button variant="outline" size="sm" onClick={() => setDialogOpen(true)} disabled={startMode !== null}>
        <Plus className="w-4 h-4 mr-2" />
        New meeting with details
      </Button>
      <Button variant="display" size="sm" onClick={() => void beginRecording('quick', {})} disabled={startMode !== null}>
        <Mic className="w-4 h-4 mr-2" />
        {startMode === 'quick' ? 'Starting...' : 'Quick start'}
      </Button>
      <NewMeetingDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        onStart={(details) => void beginRecording('details', details)}
        starting={startMode !== null}
      />
    </div>
  );
}
