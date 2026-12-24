import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import type { CapabilityRequest } from '@/services/external/capabilityApi';
import { formatTimeAgo } from '@/utils/time';
import { CLIENT_APPROVALS_PATH } from './useWaitingClientRequests';

export function WaitingClientRequests({ requests, onNavigate }: { requests: CapabilityRequest[]; onNavigate?: () => void }) {
  return (
    <ul className="divide-y" aria-label="Requests from connected clients">
      {requests.map((r) => (
        <li key={r.id} className="flex items-center justify-between gap-3 px-4 py-3" data-testid={`client-request-${r.id}`}>
          <div className="min-w-0">
            <div className="break-words text-sm font-medium">{r.card?.title ?? `Run ${r.capability}`}</div>
            <div className="mt-0.5 text-xs text-muted-foreground">
              Asked by a connected client{r.requested_at ? ` ${formatTimeAgo(r.requested_at).toLowerCase()}` : ''}
            </div>
          </div>
          <Button size="sm" variant="outline" className="shrink-0 max-[1023px]:min-h-11" asChild>
            <Link to={CLIENT_APPROVALS_PATH} onClick={onNavigate}>Review</Link>
          </Button>
        </li>
      ))}
    </ul>
  );
}
