import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { getHufPayments, hufInferenceErrorMessage, type HufPayment } from '@/services/hufInferenceApi';
import { WALLET_COPY } from '../walletCopy';

const text = (v: unknown) => (v === undefined || v === null ? '' : String(v));

export function ReceiptsDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const [rows, setRows] = useState<HufPayment[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let live = true;
    setRows(null);
    setError(null);
    getHufPayments()
      .then((r) => live && setRows(r))
      .catch((e) => live && setError(hufInferenceErrorMessage(e)));
    return () => {
      live = false;
    };
  }, [open]);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[520px]">
        <DialogHeader>
          <DialogTitle>{WALLET_COPY.receipts}</DialogTitle>
          <DialogDescription>{WALLET_COPY.manage_wallet}</DialogDescription>
        </DialogHeader>
        {error ? (
          <p role="alert" className="text-sm text-destructive">{error}</p>
        ) : rows === null ? (
          <Loader2 className="mx-auto h-5 w-5 animate-spin text-steel" aria-label="Loading" />
        ) : rows.length === 0 ? (
          <p className="text-sm text-steel">No payments yet.</p>
        ) : (
          <ul className="divide-y divide-line text-sm">
            {rows.map((p, i) => (
              <li key={text(p.order_id ?? p.id ?? i)} className="flex justify-between gap-3 py-2">
                <span className="text-ink">{text(p.created_at ?? p.created ?? p.order_id)}</span>
                <span className="text-steel">{text(p.status)}</span>
              </li>
            ))}
          </ul>
        )}
      </DialogContent>
    </Dialog>
  );
}
