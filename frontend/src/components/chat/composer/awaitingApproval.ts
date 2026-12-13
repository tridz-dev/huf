import { applyResolution, type ConfirmationResolution } from '../confirmation/confirmationResult';
import type { ToolConfirmation } from '@/services/toolConfirmation/toolConfirmationApi';

/** True while any tool call is parked on an approval card nobody has decided yet. */
export function hasPendingApproval(
  confirmations: Record<string, ToolConfirmation>,
  resolutions?: Record<string, ConfirmationResolution>,
): boolean {
  return Object.values(confirmations).some((c) => applyResolution(c, resolutions?.[c.id]).state === 'pending');
}
