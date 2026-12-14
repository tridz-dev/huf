import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { DEFAULT_RECHARGE_USD } from './RechargePresets';
import { openRecharge } from './rechargeAction';

/** One-click "Recharge $10" that opens checkout in a new tab; the same action the balance chip uses. */
export function RechargeButton({ className }: { className?: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const onClick = async () => {
    setBusy(true);
    setError(false);
    try {
      await openRecharge(DEFAULT_RECHARGE_USD);
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className={className}>
      <Button type="button" size="sm" disabled={busy} onClick={onClick}>
        Recharge ${DEFAULT_RECHARGE_USD}
      </Button>
      {error && <span className="ml-2 text-xs text-destructive">Could not open checkout. Try again.</span>}
    </div>
  );
}
