/** Friendly model names for display. The underlying id is never changed; it is what the provider call uses. */

const BRAND: Record<string, string> = {
  gemini: 'Gemini', gpt: 'GPT', openai: 'OpenAI', claude: 'Claude', llama: 'Llama', mistral: 'Mistral',
  mixtral: 'Mixtral', deepseek: 'DeepSeek', qwen: 'Qwen', grok: 'Grok', kimi: 'Kimi', command: 'Command',
};
const EMBEDDING_OWNER: Array<[RegExp, string]> = [
  [/gemini|google|text-embedding-0\d\d|embedding-0\d\d/, 'Google'],
  [/text-embedding-3|ada|openai/, 'OpenAI'],
  [/voyage/, 'Voyage'],
  [/cohere|embed-(english|multilingual)/, 'Cohere'],
];
const NOISE = new Set(['latest', 'preview', 'exp', 'experimental', 'stable', 'instruct', 'chat']);

function titleWord(token: string): string {
  const lower = token.toLowerCase();
  if (BRAND[lower]) return BRAND[lower];
  return lower.charAt(0).toUpperCase() + lower.slice(1);
}

/** `gemini-flash-latest` -> `Gemini Flash`, `gemini-embedding-001` -> `Google embeddings`. A record label wins when present. */
export function friendlyModelName(id: string | null | undefined, label?: string | null): string {
  if (label && label.trim()) return label.trim();
  const raw = (id ?? '').trim();
  if (!raw) return '';
  const bare = raw.split('/').pop() ?? raw;
  const lower = bare.toLowerCase();
  if (/embed/.test(lower)) {
    const owner = EMBEDDING_OWNER.find(([re]) => re.test(lower) || re.test(raw.toLowerCase()))?.[1];
    return owner ? `${owner} embeddings` : `${titleWord(lower.split(/[-_:]/)[0])} embeddings`;
  }
  const words = lower
    .split(/[-_:]/)
    .filter((t) => t && !NOISE.has(t) && !/^\d{3,}$/.test(t));
  // Version digits split by the id's dashes read as one version: `5-5` -> `5.5`.
  const merged: string[] = [];
  for (const w of words) {
    const prev = merged[merged.length - 1];
    if (/^\d{1,2}$/.test(w) && prev !== undefined && /^\d{1,2}$/.test(prev)) merged[merged.length - 1] = `${prev}.${w}`;
    else merged.push(w);
  }
  return merged.length ? merged.map(titleWord).join(' ') : raw;
}
