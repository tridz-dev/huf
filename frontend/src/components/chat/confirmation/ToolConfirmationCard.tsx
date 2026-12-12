import { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import {
	Confirmation,
	ConfirmationTitle,
	ConfirmationRequest,
	ConfirmationAccepted,
	ConfirmationRejected,
	ConfirmationActions,
	ConfirmationAction,
} from '@/components/ai-elements/confirmation';
import type { ExtendedToolState } from '@/components/ai-elements/types';
import {
	decideConfirmation,
	parseExpiresAt,
	confirmationErrorMessage,
	fetchConfirmation,
	getConfirmationErrorCode,
	type ToolConfirmation,
} from '@/services/toolConfirmation/toolConfirmationApi';

function formatCountdown(ms: number): string {
	const total = Math.max(0, Math.floor(ms / 1000));
	const m = Math.floor(total / 60);
	const s = total % 60;
	return `${m}:${String(s).padStart(2, '0')}`;
}

const STATE_LABEL: Record<string, string> = {
	approved: 'Sending…',
	executed: 'Approved and sent',
	denied: 'Denied',
	expired: 'Expired',
	failed: 'Approved but failed to run',
	cancelled: 'Cancelled',
};

/** An expired request the user cancelled with the run: the server sets `reason: 'cancelled'` (no text matching). */
export const isCancelledConfirmation = (c: Pick<ToolConfirmation, 'state' | 'reason'>): boolean =>
	c.state === 'expired' && c.reason === 'cancelled';

export interface ToolConfirmationCardProps {
	confirmation: ToolConfirmation;
	/** Called with the server-returned confirmation after a decision, or when an error shows the real state. */
	onUpdated?: (confirmation: ToolConfirmation) => void;
	/** Called after a successful decision so the caller can refresh the follow-up message. */
	onDecided?: (confirmation: ToolConfirmation) => void;
	/** Test seam. */
	now?: () => number;
}

export function ToolConfirmationCard({ confirmation, onUpdated, onDecided, now = Date.now }: ToolConfirmationCardProps) {
	const [busy, setBusy] = useState(false);
	const [decideError, setDecideError] = useState<string | null>(null);
	const [lockedMessage, setLockedMessage] = useState<string | null>(null);
	const wrapRef = useRef<HTMLDivElement>(null);
	const [tick, setTick] = useState(() => now());
	const expiry = parseExpiresAt(confirmation.expires_at);
	const isPending = confirmation.state === 'pending';
	const locallyExpired = isPending && expiry !== null && tick >= expiry;
	const state = locallyExpired ? 'expired' : confirmation.state;
	const actionable = state === 'pending' && !busy && !lockedMessage;

	// A card that needs a decision must not sit below the assistant prose: bring it into view when it appears.
	useEffect(() => {
		if (confirmation.state === 'pending') wrapRef.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
	}, [confirmation.id, confirmation.state]);

	useEffect(() => {
		if (!isPending || expiry === null) return;
		const id = setInterval(() => setTick(now()), 1000);
		return () => clearInterval(id);
	}, [isPending, expiry, now]);

	const toolState: ExtendedToolState = state === 'pending' ? 'approval-requested' : 'approval-responded';
	const approved = state === 'approved' || state === 'executed' || state === 'failed';
	const { summary } = confirmation;

	const decide = async (approve: boolean) => {
		if (!actionable) return;
		setBusy(true);
		setDecideError(null);
		try {
			const { confirmation: updated } = await decideConfirmation(confirmation.id, approve);
			onUpdated?.(updated);
			onDecided?.(updated);
			if (updated.state === 'failed') toast.error('The approved action failed to run.');
			else toast.success(approve ? 'Approved.' : 'Denied.');
		} catch (error) {
			const code = getConfirmationErrorCode(error);
			const text = confirmationErrorMessage(error);
			toast.error(text);
			// Only a server-confirmed outcome changes the card; any other failure never recorded a decision, so the
			// card must not claim approved/denied and stays actionable so the user can retry.
			if (code === 'expired') onUpdated?.({ ...confirmation, state: 'expired' });
			else if (code === 'execution_failed') onUpdated?.({ ...confirmation, state: 'failed' });
			else if (code === 'already_decided' || code === 'not_found' || code === 'args_changed' || code === 'role_denied') {
				// Final on the server: show its real state, or lock the card if that cannot be read.
				try {
					const real = await fetchConfirmation(confirmation.id, confirmation);
					if (real.state === 'pending') setLockedMessage(text);
					else onUpdated?.(real);
				} catch {
					setLockedMessage(code === 'already_decided' ? 'Someone already answered this.' : 'This request is gone. Ask the agent again.');
				}
			} else setDecideError(text);
		} finally {
			setBusy(false);
		}
	};

	return (
		<div ref={wrapRef} className="w-full max-w-chat-measure">
		<Confirmation
			data-testid="tool-confirmation-card"
			data-state={state}
			approval={state === 'pending' ? { id: confirmation.id } : { id: confirmation.id, approved }}
			state={toolState}
			className="w-full max-w-chat-measure"
		>
			<ConfirmationTitle className="flex flex-col gap-1 text-ui-text">
				<span className="font-medium">{summary.action ?? 'Approval needed'}</span>
				<dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-micro">
					{summary.recipient_count !== null && (<><dt className="text-steel">Recipients</dt><dd>{summary.recipient_count}</dd></>)}
					{summary.template && (<><dt className="text-steel">Template</dt><dd>{summary.template}</dd></>)}
					{summary.channel && (<><dt className="text-steel">Channel</dt><dd>{summary.channel}</dd></>)}
					{summary.details && (<><dt className="text-steel">Details</dt><dd className="whitespace-pre-wrap">{summary.details}</dd></>)}
					{summary.sample && (<><dt className="text-steel">Sample</dt><dd className="whitespace-pre-wrap">{summary.sample}</dd></>)}
				</dl>
				{state === 'pending' && expiry !== null && (
					<span className="text-micro text-steel" data-testid="confirmation-countdown">
						Expires in {formatCountdown(expiry - tick)}
					</span>
				)}
				{state !== 'pending' && (
					<span className="text-micro text-steel" data-testid="confirmation-state">{STATE_LABEL[state === 'expired' && isCancelledConfirmation(confirmation) ? 'cancelled' : state] ?? state}</span>
				)}
				{state !== 'pending' && (confirmation.outcome || confirmation.error) && (
					<span className="text-micro text-steel whitespace-pre-wrap" data-testid="confirmation-outcome">{confirmation.outcome || confirmation.error}</span>
				)}
			</ConfirmationTitle>
			<ConfirmationRequest>
				<ConfirmationActions>
					<ConfirmationAction variant="outline" disabled={!actionable} onClick={() => decide(false)}>Deny</ConfirmationAction>
					<ConfirmationAction disabled={!actionable} onClick={() => decide(true)}>Approve</ConfirmationAction>
				</ConfirmationActions>
			</ConfirmationRequest>
			{lockedMessage && state === 'pending' && (
				<p role="alert" data-testid="confirmation-locked" className="px-4 pb-3 text-micro text-destructive">{lockedMessage}</p>
			)}
			{decideError && state === 'pending' && (
				<p role="alert" data-testid="confirmation-decide-error" className="px-4 pb-3 text-micro text-destructive">{decideError}</p>
			)}
			<ConfirmationAccepted><span className="sr-only">Approved</span></ConfirmationAccepted>
			<ConfirmationRejected><span className="sr-only">Not approved</span></ConfirmationRejected>
		</Confirmation>
		</div>
	);
}
