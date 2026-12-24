import { useCallback, useEffect, useRef, useState } from 'react';
import { Bell } from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover';
import { Button } from './ui/button';
import { Badge } from './ui/badge';
import { approveFlowRun, getPendingApprovals, rejectFlowRun } from '../services/flowApi';
import type { PendingApproval } from '../services/flowApi';
import { useUser } from '../contexts/UserContext';
import { toast } from 'sonner';
import { humanizeFlowError } from '@/lib/flow-graph/flowValidation';
import { useSiteTimezone } from '@/lib/serverTime';
import { decisionMovedRun } from '@/lib/flow-run/flowRunDecision';
import { announceRunChanged } from '@/lib/flow-run/runChanged';
import { ApprovalsList } from './flow/decision/ApprovalsList';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from './ui/sheet';
import { cn } from '@/lib/utils';
import { useViewport } from '@/lib/ui/responsive';
import { WaitingClientRequests } from './external/WaitingClientRequests';
import { useWaitingClientRequests } from './external/useWaitingClientRequests';

const REFRESH_INTERVAL_MS = 60000;
/** Requests the popover shows whole before "Show all". */
export const POPOVER_PREVIEW = 4;
const FLOW_EVENTS = ['frappe:flow_paused', 'frappe:flow_completed', 'frappe:flow_error'];


export function ApprovalsBell() {
  const [approvals, setApprovals] = useState<PendingApproval[]>([]);
  const { isAuthenticated } = useUser();
  const { isPhone } = useViewport();
  const [sheetOpen, setSheetOpen] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [popoverOpen, setPopoverOpen] = useState(false);
  const closePanel = () => { setSheetOpen(false); setPopoverOpen(false); };
  const { requests: clientRequests, refetch: refetchClientRequests } = useWaitingClientRequests();
  useSiteTimezone();

  const fetchApprovals = useCallback(async () => {
    refetchClientRequests();
    try {
      const list = await getPendingApprovals();
      setApprovals(list || []);
    } catch (error) {
      console.warn('ApprovalsBell: failed to fetch pending approvals', error);
    }
  }, [refetchClientRequests]);

  useEffect(() => {
    if (!isAuthenticated) return;
    fetchApprovals();
    const interval = setInterval(fetchApprovals, REFRESH_INTERVAL_MS);
    FLOW_EVENTS.forEach((event) => window.addEventListener(event, fetchApprovals));
    return () => {
      clearInterval(interval);
      FLOW_EVENTS.forEach((event) => window.removeEventListener(event, fetchApprovals));
    };
  }, [fetchApprovals, isAuthenticated]);

  // Runs whose decision is on its way: their buttons stay off until the server has answered and the list is read again.
  const [deciding, setDeciding] = useState<Set<string>>(new Set());
  const decidingRef = useRef<Set<string>>(new Set());

  const setBusy = (flowRunId: string, busy: boolean) => {
    const next = new Set(decidingRef.current);
    if (busy) next.add(flowRunId); else next.delete(flowRunId);
    decidingRef.current = next;
    setDeciding(next);
  };

  // The success toast only follows the server's answer that the run moved on; the list is read again either way.
  const decide = async (approval: PendingApproval, decision: 'approve' | 'reject') => {
    const flowRunId = approval.flow_run_id;
    if (decidingRef.current.has(flowRunId)) return;
    setBusy(flowRunId, true);
    const approving = decision === 'approve';
    try {
      const answer = approving ? await approveFlowRun(flowRunId) : await rejectFlowRun(flowRunId);
      announceRunChanged(flowRunId);
      if (decisionMovedRun(answer, approval.current_node_id)) {
        toast.success(approving ? 'Approved. The flow will continue.' : 'Rejected. The flow will follow its rejected path.');
      } else {
        toast.error(approving ? 'Could not approve' : 'Could not reject', {
          description: 'The run did not move on, so nothing was recorded. Please try again.',
        });
      }
    } catch (error) {
      toast.error(approving ? 'Could not approve' : 'Could not reject', { description: humanizeFlowError(error) });
    } finally {
      await fetchApprovals();
      setBusy(flowRunId, false);
    }
  };

  const count = approvals.length;
  const total = count + clientRequests.length;
  const trigger = (
    <Button variant="ghost" size="icon" className="relative max-[1023px]:min-h-11 max-[1023px]:min-w-11" aria-label="Pending approvals" data-testid="flow-approvals-bell" onClick={isPhone ? () => { void fetchApprovals(); setSheetOpen(true); } : undefined}>
      <Bell className="w-4 h-4" />
      {total > 0 && (
        <Badge
          variant="destructive"
          className="absolute -top-1 -right-1 h-4 min-w-[16px] px-1 py-0 flex items-center justify-center"
          data-testid="flow-approvals-count"
        >
          {total > 9 ? '9+' : total}
        </Badge>
      )}
    </Button>
  );
  // A popover shows the first few requests whole; "Show all" opens the rest in a list that scrolls (visible bar, fade at the foot).
  const shown = !isPhone && !showAll && count > POPOVER_PREVIEW ? approvals.slice(0, POPOVER_PREVIEW) : approvals;
  const scrolls = !isPhone && total > 0;
  const body = total === 0 ? (
    <div className="px-4 py-6 text-center text-sm text-muted-foreground">No approvals waiting</div>
  ) : (
    <>
      <div
        className={cn('min-h-0 max-sm:max-h-none', scrolls && 'approvals-scroll max-h-[calc(min(var(--radix-popover-content-available-height,100dvh),100dvh-6rem)-7rem)] overflow-y-auto overscroll-contain')}
        data-testid="flow-approvals-list"
      >
        {clientRequests.length > 0 && <WaitingClientRequests requests={clientRequests} onNavigate={closePanel} />}
        <ApprovalsList approvals={shown} deciding={deciding} onDecide={decide} large={isPhone} onNavigate={closePanel} />
      </div>
      {!isPhone && count > POPOVER_PREVIEW && (
        <div className="border-t px-2 py-2">
          <Button variant="ghost" size="sm" className="w-full" data-testid="flow-approvals-show-all" onClick={() => setShowAll((v) => !v)}>
            {showAll ? 'Show fewer' : `Show all ${count} waiting`}
          </Button>
        </div>
      )}
    </>
  );

  // A phone gets a full-width sheet from the bottom; a bigger screen a popover under the bell.
  if (isPhone) {
    return (
      <>
        {trigger}
        <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
          <SheetContent side="bottom" className="flex max-h-[85dvh] flex-col gap-0 overflow-hidden rounded-t-xl p-0" data-testid="flow-approvals-panel">
            <SheetHeader className="shrink-0 border-b px-4 py-3 pr-12 text-left">
              <SheetTitle className="text-base">{total > 0 ? `Needs your approval (${total})` : 'Pending approvals'}</SheetTitle>
              <SheetDescription className="sr-only">Runs and requests waiting for your decision.</SheetDescription>
            </SheetHeader>
            <div className="min-h-0 flex-1 overflow-y-auto pb-[env(safe-area-inset-bottom)]">{body}</div>
          </SheetContent>
        </Sheet>
      </>
    );
  }
  return (
    <Popover open={popoverOpen} onOpenChange={(open) => { setPopoverOpen(open); if (open) { void fetchApprovals(); setShowAll(false); } }}>
      <PopoverTrigger asChild>{trigger}</PopoverTrigger>
      <PopoverContent align="end" className="flex max-h-[var(--radix-popover-content-available-height)] w-[min(360px,calc(100vw-1rem))] flex-col overflow-hidden p-0" data-testid="flow-approvals-panel">
        <div className="shrink-0 px-4 py-3 border-b text-sm font-semibold">{total > 0 ? `Pending approvals (${total})` : 'Pending approvals'}</div>
        {body}
      </PopoverContent>
    </Popover>
  );
}
