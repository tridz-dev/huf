import { useCallback } from 'react';
import { useUser } from '@/contexts/UserContext';
import { useResource } from '@/hooks/useResource';
import { listCapabilityRequests, type CapabilityRequest } from '@/services/external/capabilityApi';
import { useApprovalRealtime } from './useApprovalRealtime';

/** The page where a person reads such a request in full and decides it. */
export const CLIENT_APPROVALS_PATH = '/mcp?tab=published&view=approvals';

/** Requests of MCP clients that wait for this person. Someone else's request is left out: only its owner may decide it. */
export function useWaitingClientRequests(): { requests: CapabilityRequest[]; refetch: () => void } {
  const { isAuthenticated, user } = useUser();
  const resource = useResource(
    ['mcp-capabilities', 'pending'],
    async () => (await listCapabilityRequests({ state: 'pending', limit: 50 })).requests,
    { staleWhileRevalidate: false, ttlMs: 0, enabled: isAuthenticated },
  );
  const { refetch: load } = resource;
  const refetch = useCallback(() => {
    if (isAuthenticated) void load().catch(() => undefined);
  }, [isAuthenticated, load]);
  useApprovalRealtime(refetch);
  return { requests: (resource.data ?? []).filter((r) => !!user && r.requested_by === user.name), refetch };
}
