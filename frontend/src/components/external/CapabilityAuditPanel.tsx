import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { ResourceBoundary } from '@/components/ui/resource-state';
import { useResource } from '@/hooks/useResource';
import { useVisiblePolling } from './useVisiblePolling';
import { useApprovalRealtime } from './useApprovalRealtime';
import { listCapabilityRequests, type RequestState } from '@/services/external/capabilityApi';
import { formatTimeAgo } from '@/utils/time';
import type { BadgeVariant } from '@/utils/status';

const STATE_VARIANT: Record<RequestState, BadgeVariant> = {
  pending: 'outline', approved: 'success', executed: 'success', denied: 'destructive', failed: 'destructive', expired: 'secondary',
};

/** Recent approval requests. Calls that needed no approval are not recorded in a table. */
export function CapabilityAuditPanel({ scope }: { scope?: 'all' | 'own' }) {
  const resource = useResource(['mcp-capabilities', 'recent'], () => listCapabilityRequests({ limit: 100 }), { staleWhileRevalidate: false, ttlMs: 0 });
  useVisiblePolling(() => resource.refetch());
  useApprovalRealtime(() => resource.refetch());
  return (
    <div className="space-y-4">
      <Alert data-testid="audit-limits-note">
        <AlertDescription>
          This list shows calls that needed approval, newest first{scope === 'own' ? ', for your own requests' : ''}. Calls that did not
          need approval are written to the server log only, so a full audit trail needs a dedicated audit table, which does not exist yet.
        </AlertDescription>
      </Alert>
      <ResourceBoundary
        resource={resource}
        isEmpty={(d) => d.requests.length === 0}
        errorTitle="Could not load recent requests"
        empty={{ title: 'No approval requests yet' }}
      >
        {({ requests }) => (
          <div className="overflow-x-auto rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>When</TableHead>
                  <TableHead>Capability</TableHead>
                  <TableHead>Requested by</TableHead>
                  <TableHead>Outcome</TableHead>
                  <TableHead>Decided by</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {requests.map((r) => (
                  <TableRow key={r.id}>
                    <TableCell className="text-sm">{r.requested_at ? formatTimeAgo(r.requested_at) : ''}</TableCell>
                    <TableCell className={r.card ? 'text-sm' : 'font-mono text-xs'}>{r.card?.title ?? r.capability}</TableCell>
                    <TableCell className="text-sm">{r.requested_by}</TableCell>
                    <TableCell>
                      <Badge variant={STATE_VARIANT[r.state] ?? 'secondary'}>{r.state}</Badge>
                      {r.error && <div className="mt-1 text-xs text-destructive">{r.error}</div>}
                    </TableCell>
                    <TableCell className="text-sm">{r.decided_by ?? ''}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </ResourceBoundary>
    </div>
  );
}
