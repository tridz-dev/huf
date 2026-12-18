import { useEffect, useSyncExternalStore } from 'react';
import { getConnectionStatus } from '@/services/hufInferenceApi';

export interface WalletState {
  status: 'unknown' | 'disconnected' | 'connected';
  balanceUsd: number | null;
  loading: boolean;
}

const INITIAL: WalletState = { status: 'unknown', balanceUsd: null, loading: false };

let state: WalletState = INITIAL;
let inflight: Promise<void> | null = null;
let started = false;
const listeners = new Set<() => void>();

function setState(patch: Partial<WalletState>) {
  state = { ...state, ...patch };
  listeners.forEach((l) => l());
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
}

const getSnapshot = () => state;

export function getWalletState(): WalletState {
  return state;
}

/** Refresh status and balance; concurrent calls share one request. */
export function refreshWallet(): Promise<void> {
  if (inflight) return inflight;
  started = true;
  setState({ loading: true });
  inflight = (async () => {
    try {
      const s = await getConnectionStatus();
      setState({
        status: s.connected ? 'connected' : 'disconnected',
        balanceUsd: s.connected ? s.balance_usd : null,
        loading: false,
      });
    } catch {
      setState({ loading: false });
    } finally {
      inflight = null;
    }
  })();
  return inflight;
}

/** Optimistic balance update (also marks the wallet connected). */
export function setWalletBalance(balanceUsd: number) {
  setState({ status: 'connected', balanceUsd });
}

export function useHufWallet(): WalletState & { refresh: () => Promise<void> } {
  const snap = useSyncExternalStore(subscribe, getSnapshot, getSnapshot);
  useEffect(() => {
    if (!started) void refreshWallet();
  }, []);
  return { ...snap, refresh: refreshWallet };
}

/** Poll until the balance rises above prevUsd or the timeout elapses. */
export async function waitForBalanceAbove(
  prevUsd: number,
  opts: { timeoutMs?: number; intervalMs?: number } = {},
): Promise<{ risen: boolean; balanceUsd: number | null }> {
  const { timeoutMs = 30000, intervalMs = 1500 } = opts;
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    await refreshWallet();
    const b = state.balanceUsd;
    if (b !== null && b > prevUsd) return { risen: true, balanceUsd: b };
    if (Date.now() + intervalMs > deadline) return { risen: false, balanceUsd: state.balanceUsd };
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}

/** Test helper. */
export function __resetWalletStore() {
  state = INITIAL;
  inflight = null;
  started = false;
  listeners.clear();
}
