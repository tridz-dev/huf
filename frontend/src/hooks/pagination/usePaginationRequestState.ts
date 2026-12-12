import { useLayoutEffect, useRef, useState } from 'react';

export function usePaginationRequestState(paramsKey: string) {
  const isFetchingRef = useRef(false);
  const requestSeqRef = useRef(0);
  const inflightFirstPageRef = useRef<string | null>(null);
  const [requestError, setError] = useState<{ paramsKey: string; error: Error } | null>(null);
  const error = requestError?.paramsKey === paramsKey ? requestError.error : null;
  const committedParamsKey = useRef(paramsKey);

  useLayoutEffect(() => {
    if (committedParamsKey.current === paramsKey) return;
    committedParamsKey.current = paramsKey;
    requestSeqRef.current += 1;
    isFetchingRef.current = false;
    inflightFirstPageRef.current = null;
  }, [paramsKey]);

  return { isFetchingRef, requestSeqRef, inflightFirstPageRef, error, setError };
}
