import { Alert, AlertDescription } from '@/components/ui/alert';
import type { McpSkillRefreshResult } from '@/types/skill.types';

const EDITED_HERE =
  'This skill was edited here after it was imported. Applying the update would replace those edits.';

/**
 * Warning shown above a pending MCP update when the stored skill may hold local edits.
 * With no recorded import baseline the server cannot rule edits out, so it sends its own notice.
 */
export function McpLocalEditsAlert({ check }: { check: McpSkillRefreshResult }) {
  const message = check.baseline_unknown && check.notice ? check.notice : EDITED_HERE;
  return (
    <Alert variant="warning">
      <AlertDescription>{message}</AlertDescription>
    </Alert>
  );
}
