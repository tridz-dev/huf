import { Link } from 'react-router-dom';
import { AlertTriangle, Wallet } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useHufWallet } from './walletStore';
import { LOW_BALANCE_USD, WALLET_COPY, formatUsd } from './walletCopy';

/** Header balance pill; renders only while the HUF Wallet is connected. */
export function WalletChip() {
  const { status, balanceUsd } = useHufWallet();
  if (status !== 'connected' || balanceUsd === null) return null;

  const amount = formatUsd(balanceUsd);
  const low = balanceUsd < LOW_BALANCE_USD;

  return (
    <Link
      to="/ai"
      aria-label={`${WALLET_COPY.balance_label} ${amount}${low ? `, ${WALLET_COPY.low_balance}` : ''}`}
      className={cn(
        'hidden sm:inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors',
        low
          ? 'border-warning bg-warning-tint text-warning'
          : 'border-line text-ink hover:bg-panel',
      )}
    >
      <Wallet className="h-3.5 w-3.5" aria-hidden="true" />
      <span>{amount}</span>
      {low && (
        <>
          <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{WALLET_COPY.low_balance}</span>
        </>
      )}
    </Link>
  );
}
