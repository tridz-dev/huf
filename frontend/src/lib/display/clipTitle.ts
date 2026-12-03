/** Shorten text at a word boundary with an ellipsis, never mid-word. */
export function clipAtWord(text: string, limit: number): string {
  const t = text.trim();
  if (t.length <= limit) return t;
  const cut = t.slice(0, limit);
  const space = /\s/.test(t[limit]) ? limit : cut.lastIndexOf(' ');
  return `${(space > limit / 2 ? cut.slice(0, space) : cut).trimEnd()}…`;
}

/** Character budget for a conversation title in a list, by list style. */
export const TITLE_CLIP: Record<'agent_list' | 'recents_list', number> = { agent_list: 32, recents_list: 26 };

/** The title a sidebar row shows: clipped at a word boundary. The full text belongs in a tooltip. */
export function clipConversationTitle(title: string, variant: keyof typeof TITLE_CLIP | null | undefined): string {
  return clipAtWord(title, TITLE_CLIP[variant ?? 'recents_list']);
}
