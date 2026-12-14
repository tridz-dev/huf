import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { ProviderLogoRow } from '../ProviderLogos';
import { WalletSetupDialog } from '../WalletSetupDialog';
import { useHufWallet } from '../walletStore';
import { LOW_BALANCE_USD, WALLET_COPY, formatUsd } from '../walletCopy';
import { ReceiptsDialog } from './ReceiptsDialog';

/** Connected state of /ai. */
export function WalletDashboard() {
  const { balanceUsd } = useHufWallet();
  const [topup, setTopup] = useState(false);
  const [receipts, setReceipts] = useState(false);
  const low = balanceUsd !== null && balanceUsd < LOW_BALANCE_USD;

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 py-6">
      <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-line bg-panel/60 p-5">
        <div>
          <p className="font-body text-[13px] text-ink-soft">{WALLET_COPY.balance_label}</p>
          <p className="font-display text-3xl font-semibold text-ink">
            {balanceUsd === null ? '...' : formatUsd(balanceUsd)}
          </p>
          <div className="mt-1 flex gap-2">
            <Badge variant="pill-info">{WALLET_COPY.active}</Badge>
            {low && <Badge variant="pill-warning">{WALLET_COPY.low_balance}</Badge>}
          </div>
        </div>
        <div className="flex gap-2">
          <Button onClick={() => setTopup(true)}>{WALLET_COPY.recharge}</Button>
          <Button variant="outline" onClick={() => setReceipts(true)}>{WALLET_COPY.receipts}</Button>
        </div>
      </section>

      <section className="space-y-2">
        <h3 className="font-display text-lg font-semibold text-ink">{WALLET_COPY.models_included}</h3>
        <ProviderLogoRow decorative />
        <p className="font-body text-[13px] text-ink-soft">{WALLET_COPY.feature_models_body}</p>
      </section>

      <p className="font-body text-[13px] text-ink-soft">
        <Link to="/huf-inference/usage" className="text-signal-ink underline underline-offset-2">{WALLET_COPY.recent_usage}</Link>
        {' · '}
        <Link to="/providers" className="text-signal-ink underline underline-offset-2">{WALLET_COPY.own_keys_title}</Link>
      </p>

      <WalletSetupDialog open={topup} onOpenChange={setTopup} mode="topup" />
      <ReceiptsDialog open={receipts} onOpenChange={setReceipts} />
    </div>
  );
}
