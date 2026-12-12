import { createContext, useContext, useRef, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { beginMeetingRecording, type CreateMeetingParams } from '@/services/meetingApi';

type StartMode = 'quick' | 'details';

interface MeetingStartState {
  mode: StartMode | null;
  start: (mode: StartMode, details: CreateMeetingParams) => Promise<boolean>;
}

const MeetingStartContext = createContext<MeetingStartState | null>(null);

export function MeetingStartProvider({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  const [mode, setMode] = useState<StartMode | null>(null);
  const pending = useRef(false);

  const start: MeetingStartState['start'] = async (requestedMode, details) => {
    if (pending.current) return false;
    pending.current = true;
    setMode(requestedMode);
    try {
      const { meeting_name: meetingName } = await beginMeetingRecording(details);
      navigate(`/meetings/${meetingName}/record`);
      return true;
    } catch (error) {
      toast.error('Could not start recording', {
        description: error instanceof Error ? error.message : 'An unexpected error occurred.',
      });
      return false;
    } finally {
      pending.current = false;
      setMode(null);
    }
  };

  return <MeetingStartContext.Provider value={{ mode, start }}>{children}</MeetingStartContext.Provider>;
}

export function useMeetingStart() {
  const state = useContext(MeetingStartContext);
  if (!state) throw new Error('MeetingStartProvider is required');
  return state;
}
