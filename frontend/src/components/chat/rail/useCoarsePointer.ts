import { useEffect, useState } from 'react';

const QUERY = '(hover: none), (pointer: coarse)';

/** True on touch-first devices (no hover). Decided by input capability, never by screen width. */
export function useCoarsePointer(): boolean {
  const [coarse, setCoarse] = useState(() => (typeof matchMedia === 'function' ? matchMedia(QUERY).matches : false));
  useEffect(() => {
    if (typeof matchMedia !== 'function') return;
    const mql = matchMedia(QUERY);
    const onChange = () => setCoarse(mql.matches);
    onChange();
    mql.addEventListener?.('change', onChange);
    return () => mql.removeEventListener?.('change', onChange);
  }, []);
  return coarse;
}
