import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { useHufWallet } from './walletStore';
import { DEFAULT_RECHARGE_USD, LOW_BALANCE_USD, WALLET_COPY, formatUsd } from './walletCopy';
import { WalletSetupDialog } from './WalletSetupDialog';

interface Props {
  compact?: boolean;
}

export function BalanceWidget({ compact = false }: Props) {
  const { balanceUsd } = useHufWallet();
  const [open, setOpen] = useState(false);

  if (balanceUsd === null) return null;
  const low = balanceUsd < LOW_BALANCE_USD;

  return (
    <div className="flex items-center gap-2">
      <span className={compact ? 'text-sm font-medium' : 'text-2xl font-semibold'}>{formatUsd(balanceUsd)}</span>
      {low && (
        <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-800">{WALLET_COPY.low_balance}</span>
      )}
      <Button size="sm" variant={low ? 'default' : 'outline'} onClick={() => setOpen(true)}>
        Recharge
      </Button>
      <WalletSetupDialog
        open={open}
        onOpenChange={setOpen}
        mode="topup"
        initialAmount={DEFAULT_RECHARGE_USD}
      />
    </div>
  );
}
