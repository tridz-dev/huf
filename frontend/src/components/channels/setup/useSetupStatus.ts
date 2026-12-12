import { useCallback, useEffect, useLayoutEffect, useMemo, useState } from 'react';
import { getSetupStatus, type GatewayHealthStatus } from '@/services/whatsappHealthApi';

export const SETUP_POLL_MS = 3000;

export interface SetupStatus {
  loaded: boolean;
  error: string | null;
  stage: string | null;
  gateway: GatewayHealthStatus | null;
  refresh: () => Promise<void>;
}

/** Loads get_setup_status(gateway) once, then every 3s while `poll` is true. */
export function useSetupStatus(gateway: string | undefined, poll: boolean): SetupStatus {
  const [state, setState] = useState<{ loaded: boolean; error: string | null; gateway: GatewayHealthStatus | null }>({
    loaded: !gateway,
    error: null,
    gateway: null,
  });
  const session = useMemo(() => ({ gateway, active: false, epoch: 0, issued: 0, applied: 0 }), [gateway]);

  const refresh = useCallback(async () => {
    if (!session.active || !session.gateway) return;
    const epoch = session.epoch;
    const request = ++session.issued;
    const res = await getSetupStatus(session.gateway).catch(() => ({
      ok: false as const,
      error: 'Could not load setup status.',
    }));
    if (!session.active || epoch !== session.epoch || request < session.applied) return;
    session.applied = request;
    if (res.ok) setState({ loaded: true, error: null, gateway: res.data.gateway ?? null });
    else setState((s) => ({ ...s, loaded: true, error: res.error }));
  }, [session]);

  useLayoutEffect(() => {
    session.active = true;
    setState({ loaded: !session.gateway, error: null, gateway: null });
    return () => {
      session.active = false;
      session.epoch += 1;
    };
  }, [session]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (!gateway || !poll) return;
    const id = setInterval(() => void refresh(), SETUP_POLL_MS);
    return () => clearInterval(id);
  }, [gateway, poll, refresh]);

  return { ...state, stage: state.gateway?.setup_stage ?? null, refresh };
}
