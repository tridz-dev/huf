/** Header text for a group of tool calls. Internal knowledge tools read as one plain "Searched knowledge" line. */
const KNOWLEDGE_TOOL_NAMES = new Set(['knowledge_search_tool', 'get_knowledge_sources_tool']);

/** Internal knowledge tools: shown by a plain label, never by their raw names. */
export function isInternalKnowledgeTool(name: string): boolean {
  return KNOWLEDGE_TOOL_NAMES.has(name);
}

/** Display name for a tool: the plain label for internal knowledge tools, the name otherwise. */
export function plainToolName(name: string): string {
  return isInternalKnowledgeTool(name) ? 'Searched knowledge' : name;
}

export function summarizeToolGroup(names: string[]): { title: string; detail: string } {
  const counts = new Map<string, number>();
  for (const name of names) counts.set(name, (counts.get(name) ?? 0) + 1);
  if (names.length > 0 && names.every((name) => KNOWLEDGE_TOOL_NAMES.has(name))) {
    const searches = counts.get('knowledge_search_tool') ?? 0;
    return { title: 'Searched knowledge', detail: `${searches} ${searches === 1 ? 'search' : 'searches'}` };
  }
  return {
    title: `Ran ${names.length} tools`,
    detail: Array.from(counts.entries()).map(([name, count]) => `${name} ×${count}`).join(', '),
  };
}
