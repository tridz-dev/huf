import { parseConfirmationRequest, type ToolConfirmation } from '@/services/toolConfirmation/toolConfirmationApi';
import type { MessageType } from '../types';
import { applyResolution, type ConfirmationResolution } from './confirmationResult';
import { ToolConfirmationCard } from './ToolConfirmationCard';

interface Props {
  confirmations: Record<string, ToolConfirmation>;
  messages: MessageType[];
  resolutions?: Record<string, ConfirmationResolution>;
  onUpdated: (c: ToolConfirmation) => void;
  onDecided: (c?: ToolConfirmation) => void | Promise<void>;
}

export function PendingConfirmationCards({ confirmations, messages, resolutions, onUpdated, onDecided }: Props) {
  return (
    <>
      {Object.values(confirmations)
        // An approved request stays on screen as "Running" until its outcome lands: the tool runs in a background
        // job, so the card must not vanish at the click and leave nothing visible until the follow-up arrives.
        .filter((c) => ['pending', 'approved'].includes(applyResolution(c, resolutions?.[c.id]).state) && !messages.some((m) =>
          m.kind === 'Tool Result' &&
          parseConfirmationRequest(m.versions[0]?.content ?? m.tools?.[0]?.result)?.id === c.id))
        .map((c) => (
          <ToolConfirmationCard
            key={`confirmation-${c.id}`}
            confirmation={c}
            onUpdated={onUpdated}
            onDecided={onDecided}
          />
        ))}
    </>
  );
}
