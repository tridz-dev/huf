import { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import {
  getHufBalance,
  getHufRechargeLink,
  microsToUsd,
  type HufBalance,
} from '@/services/hufInferenceAccountApi';
import { DEFAULT_RECHARGE_USD, RechargePresets } from './RechargePresets';

const LOW_BALANCE_USD = 2;

interface Props {
  compact?: boolean;
}

export function BalanceWidget({ compact = false }: Props) {
  const [balance, setBalance] = useState<HufBalance | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [amount, setAmount] = useState(DEFAULT_RECHARGE_USD);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    getHufBalance()
      .then((b) => live && setBalance(b))
      .catch(() => live && setError('Balance unavailable'));
    return () => {
      live = false;
    };
  }, []);

  const recharge = async (usd: number) => {
    setBusy(true);
    setError(null);
    try {
      const { url } = await getHufRechargeLink(usd);
      window.open(url, '_blank', 'noopener,noreferrer');
    } catch {
      setError('Could not open checkout. Try again.');
    } finally {
      setBusy(false);
    }
  };

  if (!balance) return error ? <span className="text-sm text-muted-foreground">{error}</span> : null;

  const usd = microsToUsd(balance.balance_usd_micros);
  const low = usd < LOW_BALANCE_USD;

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-2">
        <span className={compact ? 'text-sm font-medium' : 'text-2xl font-semibold'}>${usd.toFixed(2)}</span>
        {low && (
          <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-800">Low balance</span>
        )}
        {low ? (
          <Button size="sm" disabled={busy} onClick={() => recharge(DEFAULT_RECHARGE_USD)}>
            Recharge ${DEFAULT_RECHARGE_USD}
          </Button>
        ) : (
          <Button size="sm" variant="outline" onClick={() => setOpen((o) => !o)}>
            Recharge
          </Button>
        )}
      </div>
      {open && !low && (
        <div className="flex flex-col gap-2">
          <RechargePresets value={amount} onChange={setAmount} />
          <p className="text-xs text-muted-foreground">
            Pay only for what you use. Balance valid 12 months. Credit is not withdrawable.
          </p>
          <div>
            <Button size="sm" disabled={busy} onClick={() => recharge(amount)}>
              Recharge ${amount}
            </Button>
            <span className="ml-2 text-xs text-muted-foreground">opens secure checkout in a new tab</span>
          </div>
        </div>
      )}
      {error && <span className="text-xs text-destructive">{error}</span>}
    </div>
  );
}
