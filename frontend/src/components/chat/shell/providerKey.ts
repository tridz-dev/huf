/**
 * Detection of the "AI provider has no API key" failure (B-01b).
 *
 * The server surfaces it either raw ("Password not found for AI Provider
 * OpenAI api_key") or already reworded by huf.ai.graph.error_copy ("The AI
 * provider OpenAI has no key saved. Open AI Providers to add it."). Both
 * shapes are recognised here so a run error, agent state text or streamed
 * reply all land in the same actionable state.
 */
const PATTERNS: RegExp[] = [
  /password not found for ai provider\s+(.+?)\s+api_key/i,
  /the ai provider\s+(.+?)\s+has no key saved/i,
];
const LOOSE = /(no|missing|without)\s+(an?\s+)?(ai\s+)?(provider\s+)?api[ _]?key|api[ _]key (is )?(not set|missing|required)/i;

function textOf(input: unknown): string {
  if (typeof input === 'string') return input;
  if (input && typeof input === 'object') {
    const e = input as { message?: unknown; exception?: unknown; error?: unknown };
    return [e.message, e.exception, e.error].filter((v): v is string => typeof v === 'string').join(' ');
  }
  return '';
}

export function isMissingProviderKeyError(input: unknown): boolean {
  const text = textOf(input);
  if (!text) return false;
  return PATTERNS.some((p) => p.test(text)) || LOOSE.test(text);
}

/** Provider name when the message carries it (e.g. "OpenAI"), else null. */
export function providerNameFromError(input: unknown): string | null {
  const text = textOf(input);
  for (const pattern of PATTERNS) {
    const match = pattern.exec(text);
    if (match) return match[1].trim();
  }
  return null;
}

/** Window event other surfaces (e.g. the message error card) can dispatch to raise the shell banner. */
export const PROVIDER_KEY_MISSING_EVENT = 'huf:provider-key-missing';

export function dispatchProviderKeyMissing(detail?: { provider?: string | null }) {
  window.dispatchEvent(new CustomEvent(PROVIDER_KEY_MISSING_EVENT, { detail }));
}
