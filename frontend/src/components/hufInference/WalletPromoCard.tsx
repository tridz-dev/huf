import { useState } from 'react';
import { Wallet } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { ProviderLogoRow } from './ProviderLogos';
import { WalletSetupDialog } from './WalletSetupDialog';
import type { CheckoutResult } from './useWalletCheckout';
import { useHufWallet } from './walletStore';
import { DEFAULT_RECHARGE_USD, WALLET_COPY, fmt } from './walletCopy';

export type WalletPromoState = 'promo' | 'empty';

interface WalletPromoCardProps {
  variant: 'inline' | 'hero';
  onComplete?: (result: CheckoutResult) => void;
  onUseOwnKey?: () => void;
  /** Test hook: render this state regardless of the wallet. */
  forceState?: WalletPromoState;
}

export function WalletPromoCard({ variant, onComplete, onUseOwnKey, forceState }: WalletPromoCardProps) {
  const wallet = useHufWallet();
  const [open, setOpen] = useState(false);

  let state: WalletPromoState | null = forceState ?? null;
  if (!state) {
    if (wallet.status === 'disconnected') state = 'promo';
    else if (wallet.status === 'connected' && (wallet.balanceUsd ?? 0) <= 0) state = 'empty';
  }
  if (!state) return null;

  const hero = variant === 'hero';
  const amount = `$${DEFAULT_RECHARGE_USD}`;
  const isPromo = state === 'promo';

  return (
    <div
      className={cn(
        'mx-auto flex w-full max-w-xl flex-col items-center rounded-xl border border-line bg-panel/60 text-center',
        hero ? 'gap-4 px-6 py-10' : 'gap-3 px-5 py-6',
      )}
    >
      <span className="flex size-10 items-center justify-center rounded-lg bg-signal/10 text-signal">
        <Wallet className="size-5" aria-hidden />
      </span>
      <h3 className={cn('font-display font-semibold text-ink', hero ? 'text-xl' : 'text-base')}>
        {isPromo ? WALLET_COPY.promo_title : WALLET_COPY.empty_title}
      </h3>
      <p className="max-w-md font-body text-[13px] text-ink-soft">
        {isPromo ? WALLET_COPY.promo_body : WALLET_COPY.empty_body}
      </p>
      <ProviderLogoRow />
      <Button className="w-full max-w-[240px]" onClick={() => setOpen(true)}>
        {isPromo ? fmt('promo_cta', { amount }) : fmt('empty_cta', { amount })}
      </Button>
      <p className="font-body text-[12px] text-ink-soft">{WALLET_COPY.change_amount}</p>
      {onUseOwnKey ? (
        <Button
          variant="link"
          size="sm"
          className="h-auto p-0 text-[13px] text-signal-ink underline underline-offset-2"
          onClick={onUseOwnKey}
        >
          {WALLET_COPY.use_own_key}
        </Button>
      ) : (
        // New tab keeps the agent draft in this tab untouched.
        <a
          href="/providers?starter="
          target="_blank"
          rel="noopener noreferrer"
          className="text-[13px] text-signal-ink underline underline-offset-2 hover:text-ink"
        >
          {WALLET_COPY.use_own_key}
        </a>
      )}
      <WalletSetupDialog
        open={open}
        onOpenChange={setOpen}
        mode={isPromo ? 'setup' : 'topup'}
        initialAmount={DEFAULT_RECHARGE_USD}
        onComplete={onComplete}
      />
    </div>
  );
}
