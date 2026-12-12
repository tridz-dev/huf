import { useState } from 'react';
import { Bug } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { VariableInspectorDrawer } from './VariableInspectorDrawer';

/** "Inspect variables" for a finished or stopped test run in the run viewer. The server redacts the values; nothing is hidden here. */
export function RunInspectButton({ flowId, flowRunId }: { flowId: string; flowRunId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button type="button" variant="outline" size="sm" className="gap-1.5" data-testid="flow-run-inspect" onClick={() => setOpen(true)}>
        <Bug className="h-4 w-4" aria-hidden /> Inspect variables
      </Button>
      <VariableInspectorDrawer open={open} onOpenChange={setOpen} flowId={flowId} flowRunId={flowRunId} />
    </>
  );
}
