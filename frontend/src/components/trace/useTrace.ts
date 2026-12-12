import { useEffect, useState } from 'react';
import { getTrace, type TraceContract, type TraceRunDoctype } from '@/services/trace/traceApi';

export interface UseTraceResult {
  trace: TraceContract | null;
  loading: boolean;
  /** True once the request finished with no usable contract (API absent, denied or newer schema). */
  unavailable: boolean;
}

/** Load the unified trace for a run once `enabled` (so the Trace tab fetches lazily). */
export function useTrace(runName: string | undefined, runDoctype: TraceRunDoctype, enabled = true): UseTraceResult {
  const [state, setState] = useState<UseTraceResult>({ trace: null, loading: false, unavailable: false });

  useEffect(() => {
    if (!runName || !enabled) return;
    let cancelled = false;
    setState({ trace: null, loading: true, unavailable: false });
    getTrace(runName, runDoctype).then((trace) => {
      if (!cancelled) setState({ trace, loading: false, unavailable: trace === null });
    });
    return () => {
      cancelled = true;
    };
  }, [runName, runDoctype, enabled]);

  return state;
}
