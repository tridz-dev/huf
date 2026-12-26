import { useState } from 'react';
import { Check, X } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { ResourceBoundary } from '@/components/ui/resource-state';
import { useResource } from '@/hooks/useResource';
import { useVisiblePolling } from './useVisiblePolling';
import { useApprovalRealtime } from './useApprovalRealtime';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { confirmationErrorMessage, getConfirmationErrorCode } from '@/services/toolConfirmation/toolConfirmationApi';
import { decideCapabilityRequest, invalidateCapabilityData, listCapabilityRequests, type CapabilityRequest, type RequestCard } from '@/services/external/capabilityApi';
import { formatTimeAgo } from '@/utils/time';

/** A path on this site, never another address. */
const isSitePath = (url: string) => /^\/(?![/\\])/.test(url);

/** What will happen when the person approves, one fact per line. */
function RequestFacts({ card }: { card: RequestCard }) {
  return (
    <>
      <dl className="mt-3 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-[max-content_minmax(0,1fr)]">
        {card.facts.map(({ label, value }) => (
          <div key={label} className="sm:contents">
            <dt className="text-steel">{label}</dt>
            <dd className="break-words">{value}</dd>
          </div>
        ))}
      </dl>
      {card.shortened && <p className="mt-2 text-xs text-steel">Some details were shortened.</p>}
      {card.preview_url && isSitePath(card.preview_url) && (
        <a href={card.preview_url} target="_blank" rel="noreferrer" className="mt-3 inline-block text-sm underline underline-offset-2">Open the preview</a>
      )}
    </>
  );
}

/** Requests from MCP clients that wait for the requesting user. Nothing is ever approved automatically. */
export function CapabilityApprovalsPanel() {
  const resource = useResource(
    ['mcp-capabilities', 'pending'],
    async () => (await listCapabilityRequests({ state: 'pending', limit: 50 })).requests,
    { staleWhileRevalidate: false, ttlMs: 0 },
  );
  useVisiblePolling(() => resource.refetch());
  useApprovalRealtime(() => resource.refetch());
  const [busy, setBusy] = useState<string | null>(null);

  const decide = async (req: CapabilityRequest, approve: boolean) => {
    setBusy(req.id);
    try {
      await decideCapabilityRequest(req.id, approve);
      toast.success(approve ? 'Approved. The client can now run it once.' : 'Denied');
    } catch (e) {
      const code = getConfirmationErrorCode(e);
      if (code === 'args_changed' && req.card) toast.error('The page changed after this request, so it was not approved. Ask the client to request it again.');
      else toast.error(code ? confirmationErrorMessage(e) : getFrappeErrorMessage(e));
    } finally {
      setBusy(null);
      invalidateCapabilityData();
      await resource.refetch().catch(() => undefined);
    }
  };

  return (
    <ResourceBoundary
      resource={resource}
      errorTitle="Could not load approval requests"
      empty={{ title: 'No requests waiting', description: 'When an external client calls a capability that needs approval, it appears here.' }}
    >
      {(rows) => (
        <ul className="space-y-3" aria-label="Pending capability approvals">
          {rows.map((req) => (
            <li key={req.id} className="rounded-md border p-4" data-testid={`approval-${req.id}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className={req.card ? 'text-sm font-medium' : 'font-mono text-sm'}>{req.card?.title ?? req.capability}</span>
                  <span className="ml-2 text-xs text-steel">requested {req.requested_at ? formatTimeAgo(req.requested_at) : ''}</span>
                </div>
                <Badge variant="pill-warning">Waiting for you</Badge>
              </div>
              {req.card ? <RequestFacts card={req.card} /> : (
                <>
                  <p className="mt-2 text-xs text-steel">Arguments the client sent (sensitive values are hidden)</p>
                  <pre className="mt-1 max-h-48 overflow-auto rounded bg-paper-deep p-3 text-xs">{JSON.stringify(req.arguments, null, 2)}</pre>
                </>
              )}
              <div className="mt-3 flex gap-2">
                <Button size="sm" disabled={busy === req.id} onClick={() => decide(req, true)}>
                  <Check className="mr-1 h-4 w-4" />Approve
                </Button>
                <Button size="sm" variant="outline" disabled={busy === req.id} onClick={() => decide(req, false)}>
                  <X className="mr-1 h-4 w-4" />Deny
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </ResourceBoundary>
  );
}
