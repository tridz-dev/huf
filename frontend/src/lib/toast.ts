/**
 * Flow editor toasts: success disappears after 3 s, errors after 6 s (long enough to read the reason),
 * plain messages (with an Undo action) after 5 s, info after 4 s, warnings after 8 s. All are dismissible (the Toaster shows a close button). A caller can still pass its own `duration`.
 */
import { toast as base, type ExternalToast } from 'sonner';
import { relayToast } from '@/embed/hostUi';

type Message = Parameters<typeof base>[0];

const DURATION = { success: 3000, error: 6000, info: 4000, warning: 8000, message: 5000 } as const;

const withDuration = (fn: (m: Message, d?: ExternalToast) => string | number, ms: number) =>
  (message: Message, data?: ExternalToast) => fn(message, { duration: ms, ...data });

const plain = withDuration(base as never, DURATION.message);
/** Embedded with a host that shows toasts (contract 1.2): plain text toasts go to the host. */
const message = (m: Message, d?: ExternalToast) => (relayToast('message', m, d) ? '' : plain(m, d));

export const toast = Object.assign(message, base, {
  success: withDuration(base.success, DURATION.success),
  error: withDuration(base.error, DURATION.error),
  info: withDuration(base.info, DURATION.info),
  warning: withDuration(base.warning, DURATION.warning),
});
