/** Statuses that must never show in Recents (Hidden/Archived/Trashed/Deleted). */
export const INACTIVE_CONVERSATION_STATUSES = ['Hidden', 'Archived', 'Trashed', 'Deleted'];

export function buildChatListFilters({
  project,
  agent,
  channels,
}: {
  project?: string;
  agent?: string;
  channels: string[];
}): unknown[][] {
  return [
    ['channel', 'in', channels],
    ['status', 'not in', INACTIVE_CONVERSATION_STATUSES],
    ...(project ? [['project', '=', project]] : []),
    ...(agent ? [['agent', '=', agent]] : []),
  ];
}
