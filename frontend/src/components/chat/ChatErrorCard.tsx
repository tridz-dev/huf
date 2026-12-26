import { useEffect } from "react";
import { AlertCircle, RefreshCw, Square } from "lucide-react";
import { dispatchProviderKeyMissing, isMissingProviderKeyError, providerNameFromError } from "./shell/providerKey";
import { CANCELLED_BY_USER } from "./composer/runControl";
import { Button } from "@/components/ui/button";
import { CopyButton } from "./CopyButton";
import { WALLET_COPY } from "@/components/hufInference/walletCopy";
import { RechargeButton } from "@/components/hufInference/RechargeButton";

interface ChatErrorCardProps {
    error: string;
    /** Re-attempts the user turn that failed. Omitted when the source turn is unknown. */
    onRetry?: () => void;
    /** True while a turn is already in flight, to prevent overlapping runs. */
    retryDisabled?: boolean;
}

/** The gateway's empty-wallet (402) copy. */
export const isEmptyWalletError = (error: string) => /HUF (Inference balance is used up|Wallet is empty)/i.test(error);

const NETWORK_ERROR = /failed to fetch|networkerror|network request failed|load failed|network error|err_internet_disconnected/i;

/** Plain-language title and text for a failed run; connection problems read as being offline. */
export function describeChatError(
    error: string,
    online: boolean = typeof navigator === 'undefined' || navigator.onLine !== false
): { title: string; message: string; offline: boolean } {
    if (!online || NETWORK_ERROR.test(error)) {
        return {
            title: 'Message not sent',
            message: 'You appear to be offline. Check your connection and try again.',
            offline: true,
        };
    }
    return { title: 'Agent run failed', message: error, offline: false };
}

/**
 * Visually distinct error state for failed agent runs — replaces the
 * assistant bubble / endless loading state when a run fails.
 */
export function ChatErrorCard({ error, onRetry, retryDisabled }: ChatErrorCardProps) {
    const described = describeChatError(error);
    const emptyWallet = isEmptyWalletError(error);
    const title = emptyWallet ? WALLET_COPY.empty_title : described.title;
    const message = emptyWallet ? WALLET_COPY.empty_body : described.message;
    // A run that failed for want of a provider key raises the shell's "add a provider key" banner (B-01b).
    useEffect(() => {
        if (isMissingProviderKeyError(error)) {
            dispatchProviderKeyMissing({ provider: providerNameFromError(error) });
        }
    }, [error]);
    return (
        <div role="alert" className="w-full rounded-lg border border-destructive/40 bg-destructive/10 p-3">
            <div className="flex items-start gap-2">
                <AlertCircle className="h-4 w-4 mt-0.5 shrink-0 text-destructive" />
                <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium text-destructive">{title}</p>
                    <p className="text-sm text-destructive/90 whitespace-pre-wrap break-words">{message}</p>
                    {emptyWallet && <RechargeButton className="mt-2" onComplete={onRetry} />}
                    {onRetry && (
                        <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            className="mt-2 h-7 gap-1.5 text-xs"
                            onClick={onRetry}
                            disabled={retryDisabled}
                        >
                            <RefreshCw className="h-3.5 w-3.5" />
                            Retry
                        </Button>
                    )}
                </div>
                <CopyButton content={error} />
            </div>
        </div>
    );
}

/** True when the run ended because the user stopped it (not a failure). */
export function isStoppedByUser(error: string | undefined | null): boolean {
    return error === CANCELLED_BY_USER;
}

/** Neutral end-of-run marker for a run the user stopped; any partial reply stays above it. */
export function StoppedNotice() {
    return (
        <p
            role="status"
            className="flex items-center gap-1.5 text-micro text-steel"
            data-testid="stopped-notice"
        >
            <Square className="size-[10px] shrink-0 fill-current" aria-hidden="true" />
            Stopped
        </p>
    );
}
