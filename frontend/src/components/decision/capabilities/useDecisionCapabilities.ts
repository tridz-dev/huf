import { useEffect, useState } from 'react';
import { usePermissions } from '@/contexts/PermissionsContext';
import { getDecisionCapabilities } from '@/services/decision/decisionApi';
import type { DecisionCapabilitiesInfo } from '@/types/decision.types';

export interface DecisionCapabilitiesState {
  loading: boolean;
  canRun: boolean;
  canAuthor: boolean;
  canAdmin: boolean;
  /** null while unknown (loading, or the endpoint was unreachable). */
  runtimeEnabled: boolean | null;
}

/**
 * Decision capabilities and the runtime kill-switch for the signed-in user, backed by
 * `get_decision_capabilities`. While loading, or if the call fails, it falls back to the
 * session capabilities from PermissionsContext so a page never renders as denied by mistake.
 * The server stays the authority: this only decides what to show.
 */
export function useDecisionCapabilities(): DecisionCapabilitiesState {
  const { hasCapability } = usePermissions();
  const [info, setInfo] = useState<DecisionCapabilitiesInfo | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const data = await getDecisionCapabilities();
        if (alive) setInfo(data);
      } catch {
        if (alive) setInfo(null);
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  return {
    loading,
    canRun: info ? info.can_run : hasCapability('decision.run'),
    canAuthor: info ? info.can_author : hasCapability('decision.author'),
    canAdmin: info ? info.can_admin : hasCapability('decision.admin'),
    runtimeEnabled: info ? info.runtime_enabled : null,
  };
}
