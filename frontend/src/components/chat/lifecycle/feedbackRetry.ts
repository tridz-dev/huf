/** Local placeholder ids (`assistant-<ms>`) used before the server has stored the answer. */
export function isPersistedMessageId(id: string | undefined): id is string {
  return !!id && !/^(assistant|user)-\d+$/.test(id);
}

/** True when the server rejected a feedback link because the answer row is not stored yet. */
export function isMessageNotYetStored(error: unknown): boolean {
  const e = error as { exceptionType?: string; message?: string } | null | undefined;
  if (!e) return false;
  if (e.exceptionType === 'LinkValidationError') return true;
  return /could not find agent message/i.test(String(e.message ?? ''));
}

const DEFAULT_DELAYS_MS = [800, 1500, 2500, 4000];

/**
 * Runs `attempt`, quietly retrying while the answer row is still being stored. Any other error,
 * or running out of retries, is thrown to the caller.
 */
export async function submitWithStoreRetry(
  attempt: () => Promise<void>,
  options: { delaysMs?: number[]; sleep?: (ms: number) => Promise<void> } = {},
): Promise<void> {
  const delays = options.delaysMs ?? DEFAULT_DELAYS_MS;
  const sleep = options.sleep ?? ((ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)));
  for (let i = 0; ; i += 1) {
    try {
      await attempt();
      return;
    } catch (error) {
      if (i >= delays.length || !isMessageNotYetStored(error)) throw error;
      await sleep(delays[i]);
    }
  }
}
