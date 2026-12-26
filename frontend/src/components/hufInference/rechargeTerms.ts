import { useEffect, useState } from 'react';
import { getRechargeTerms } from '@/services/hufInferenceApi';
import type { RechargeTerms } from './walletCopy';

let cached: RechargeTerms | null = null;
let inflight: Promise<RechargeTerms | null> | null = null;

function load(): Promise<RechargeTerms | null> {
  if (cached) return Promise.resolve(cached);
  inflight ??= getRechargeTerms()
    .then((t) => {
      cached = t; // a failure (null) is not cached, so the next mount retries
      return t;
    })
    .finally(() => {
      inflight = null;
    });
  return inflight;
}

/** Test hook: forget the cached terms. */
export function resetRechargeTerms() {
  cached = null;
  inflight = null;
}

/** The gateway's recharge fee terms, or null until loaded or when unavailable. */
export function useRechargeTerms(): RechargeTerms | null {
  const [terms, setTerms] = useState<RechargeTerms | null>(cached);
  useEffect(() => {
    let live = true;
    void load().then((t) => live && setTerms(t));
    return () => {
      live = false;
    };
  }, []);
  return terms;
}
