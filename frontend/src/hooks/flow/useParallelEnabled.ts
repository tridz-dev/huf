/**
 * Whether Flows may run steps in parallel: `Agent Settings.flow_parallel_enabled` read through a read-only endpoint open to every signed-in user (Agent Settings is System Manager only), the same switch the server checks
 * before it accepts or runs a parallel step. Loaded once per page load; an unknown answer means "off", so the
 * Run in parallel card and the loop's at-the-same-time choice are never offered on a failed lookup.
 */
import { useEffect, useState } from 'react';
import { call } from '@/lib/frappe-sdk';

async function fetchParallelEnabled(): Promise<boolean> {
  const result = await call.get('huf.ai.flow.parallel.status.get_parallel_status');
  return Boolean(result?.message?.enabled);
}

let cached: boolean | null = null;
let inFlight: Promise<boolean> | null = null;

export function loadParallelEnabled(force = false): Promise<boolean> {
  if (!force && cached !== null) return Promise.resolve(cached);
  if (!force && inFlight) return inFlight;
  const request = fetchParallelEnabled()
    .then((enabled) => (cached = enabled))
    .catch(() => (cached = false))
    .finally(() => {
      if (inFlight === request) inFlight = null;
    });
  inFlight = request;
  return request;
}

/** Forget the cached value (tests, or after the setting changes). */
export function resetParallelEnabled() {
  cached = null;
  inFlight = null;
}

export function useParallelEnabled(): boolean {
  const [on, setOn] = useState<boolean>(cached ?? false);
  useEffect(() => {
    let alive = true;
    loadParallelEnabled().then((v) => alive && setOn(v));
    return () => {
      alive = false;
    };
  }, []);
  return on;
}

/** The palette card id of the Run in parallel step. */
export const PARALLEL_ACTION = 'parallel';
