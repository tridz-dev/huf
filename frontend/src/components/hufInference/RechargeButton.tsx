import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { DEFAULT_RECHARGE_USD, fmt, formatUsd } from './walletCopy';
import { WalletSetupDialog } from './WalletSetupDialog';
import type { CheckoutResult } from './useWalletCheckout';

interface Props {
  className?: string;
  /** Called after a successful top-up, e.g. so the caller can retry. */
  onComplete?: (result: CheckoutResult) => void;
}

/** One-click "Add $10 credit" that opens the centered wallet dialog in top-up mode. */
export function RechargeButton({ className, onComplete }: Props) {
  const [open, setOpen] = useState(false);
  return (
    <div className={className}>
      <Button type="button" size="sm" onClick={() => setOpen(true)}>
        {fmt('empty_cta', { amount: formatUsd(DEFAULT_RECHARGE_USD).replace('.00', '') })}
      </Button>
      <WalletSetupDialog
        open={open}
        onOpenChange={setOpen}
        mode="topup"
        initialAmount={DEFAULT_RECHARGE_USD}
        onComplete={onComplete}
      />
    </div>
  );
}
