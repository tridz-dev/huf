import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, Loader2, Wallet } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Dialog, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import {
  DialogScrollBody,
  DialogScrollContent,
  DialogScrollFooter,
  DialogScrollHeader,
} from '@/components/ui/dialog-scroll';
import { Input } from '@/components/ui/input';
import { InputOTP, InputOTPGroup, InputOTPSlot } from '@/components/ui/input-otp';
import { Label } from '@/components/ui/label';
import { RechargePresets } from './RechargePresets';
import { WALLET_TERMS_URL, WALLET_COPY, creditFor, feeBreakdown, fmt, formatUsd, gstNote, minRechargeUsd, paymentNote } from './walletCopy';
import { useRechargeTerms } from './rechargeTerms';
import { useWalletCheckout, type CheckoutMode, type CheckoutResult } from './useWalletCheckout';

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: CheckoutMode;
  initialAmount?: number;
  onComplete?: (result: CheckoutResult) => void;
}

const BUSY = ['verifying', 'opening', 'paying', 'confirming'];

export function WalletSetupDialog({ open, onOpenChange, mode, initialAmount, onComplete }: Props) {
  const co = useWalletCheckout(mode, { initialAmount });
  const { phase, amount } = co;
  const terms = useRechargeTerms();
  const [emailText, setEmailText] = useState('');
  const [code, setCode] = useState('');
  const completed = useRef(false);
  const opener = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (open) {
      completed.current = false;
      opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    }
  }, [open]);

  const busy = BUSY.includes(phase);
  const paying = phase === 'paying';
  const onCodeStep = !['idle', 'sending_code'].includes(phase) && mode === 'setup';
  const amountValid = amount > 0 && amount >= minRechargeUsd(terms);
  const emailValid = /^\S+@\S+\.\S+$/.test(emailText.trim());
  const credit = formatUsd(creditFor(amount));

  useEffect(() => {
    if (phase !== 'done' || !co.result || completed.current) return;
    completed.current = true;
    onOpenChange(false);
    onComplete?.(co.result);
  }, [phase, co.result, onOpenChange, onComplete]);

  const handleOpenChange = (next: boolean) => {
    if (!next && busy) return;
    onOpenChange(next);
  };

  const submitCode = (value: string) => {
    if (value.length === 6 && phase === 'code') void co.verify(value);
  };

  const stepNo = onCodeStep ? 2 : 1;
  const statusText =
    phase === 'verifying' || phase === 'opening' || phase === 'paying'
      ? `${WALLET_COPY.verified} · ${WALLET_COPY.opening_payment}`
      : phase === 'confirming'
        ? WALLET_COPY.confirming
        : phase === 'link_pending'
          ? WALLET_COPY.link_pending
          : null;

  const preventWhilePaying = (e: Event) => {
    if (paying || busy) e.preventDefault();
  };

  const gst = gstNote(amount, terms);
  const breakdown = feeBreakdown(amount, terms);
  const presets = (
    <>
      <RechargePresets value={amount} onChange={co.setAmount} disabled={busy} />
      <div aria-live="polite">
        {amountValid && (
          <p className="rounded-md bg-good-tint px-3 py-2 text-sm text-good">
            {fmt('receive_credit', { credit })}
          </p>
        )}
      </div>
      {amountValid && breakdown && <p className="text-sm text-ink">{breakdown}</p>}
      {amountValid && gst && <p className="text-xs text-steel">{gst}</p>}
      {amountValid && breakdown && <p className="text-xs text-steel">{WALLET_COPY.fee_not_refunded}</p>}
    </>
  );

  return (
    <Dialog open={open} onOpenChange={handleOpenChange} modal={!paying}>
      <DialogScrollContent
        className={busy ? 'sm:max-w-[460px] [&>button:last-child]:pointer-events-none [&>button:last-child]:opacity-30' : 'sm:max-w-[460px]'}
        onInteractOutside={preventWhilePaying}
        onPointerDownOutside={preventWhilePaying}
        onEscapeKeyDown={preventWhilePaying}
        onCloseAutoFocus={(e) => {
          // Success hands focus to the caller (model row / create button); otherwise return it to the opener.
          if (completed.current) return;
          e.preventDefault();
          opener.current?.focus();
        }}
      >
        {busy && (
          <span title="Finishing payment" aria-hidden className="absolute right-3 top-3 z-10 h-7 w-7 cursor-not-allowed" />
        )}
        <DialogScrollHeader className="space-y-3 text-left">
          <Badge variant="pill-info" className="w-fit gap-1">
            <Wallet className="h-3.5 w-3.5" aria-hidden />
            {WALLET_COPY.brand}
          </Badge>
          {mode === 'setup' && (
            <div className="space-y-1">
              <div className="grid grid-cols-2 gap-1 text-xs">
                <span aria-current={stepNo === 1 ? 'step' : undefined} className={stepNo === 1 ? 'font-medium text-ink' : 'text-steel'}>{WALLET_COPY.step_account}</span>
                <span aria-current={stepNo === 2 ? 'step' : undefined} className={stepNo === 2 ? 'font-medium text-ink' : 'text-steel'}>{WALLET_COPY.step_payment}</span>
              </div>
              <div className="grid grid-cols-2 gap-1" aria-hidden>
                <div className="h-1 rounded bg-signal" />
                <div className={`h-1 rounded ${stepNo === 2 ? 'bg-signal' : 'bg-line'}`} />
              </div>
              <p className="text-xs text-steel">{fmt('step_of', { n: stepNo, total: 2 })}</p>
            </div>
          )}
          <DialogTitle>
            {mode === 'topup' ? WALLET_COPY.topup_title : onCodeStep ? WALLET_COPY.code_title : WALLET_COPY.setup_title}
          </DialogTitle>
          <DialogDescription>
            {mode === 'topup' ? (
              WALLET_COPY.topup_sub
            ) : onCodeStep ? (
              <>
                {fmt('code_sub', { email: co.email })}{' '}
                <button
                  type="button"
                  className="text-signal underline"
                  disabled={busy}
                  onClick={() => {
                    setCode('');
                    co.backToAccount();
                  }}
                >
                  {WALLET_COPY.code_change}
                </button>
              </>
            ) : (
              WALLET_COPY.setup_sub
            )}
          </DialogDescription>
        </DialogScrollHeader>

        <DialogScrollBody className={`space-y-4 py-4 ${mode === 'setup' ? 'sm:min-h-[340px]' : ''}`}>
          {mode === 'topup' && presets}

          {mode === 'setup' && !onCodeStep && (
            <>
              <div className="space-y-1.5">
                <Label htmlFor="wallet-email">{WALLET_COPY.email_label}</Label>
                <Input
                  id="wallet-email"
                  type="email"
                  autoComplete="email"
                  value={emailText}
                  disabled={phase === 'sending_code'}
                  onChange={(e) => setEmailText(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label>{WALLET_COPY.amount_label}</Label>
                {presets}
              </div>
              <p className="text-xs text-steel">{WALLET_COPY.setup_footnote}</p>
              <p className="text-xs text-steel">{WALLET_COPY.validity}</p>
            </>
          )}

          {mode === 'setup' && onCodeStep && (
            <>
              <div role="group" aria-labelledby="wallet-code-label" className="space-y-2">
              <Label id="wallet-code-label" htmlFor="wallet-code">{WALLET_COPY.verification_code}</Label>
              <InputOTP
                id="wallet-code"
                containerClassName="w-full"
                maxLength={6}
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="^[0-9]*$"
                value={code}
                disabled={phase !== 'code'}
                onChange={setCode}
                onComplete={submitCode}
                aria-label={WALLET_COPY.verification_code}
              >
                <InputOTPGroup className="w-full justify-between gap-2">
                  {[0, 1, 2, 3, 4, 5].map((i) => (
                    <InputOTPSlot key={i} index={i} className="h-11 min-w-0 flex-1 rounded-md border" />
                  ))}
                </InputOTPGroup>
              </InputOTP>
              </div>
              <p className="text-xs text-steel">{WALLET_COPY.code_expiry}</p>
              <p aria-live="polite" className="text-sm text-steel">{paymentNote(amount, terms)}</p>
              <Button
                type="button"
                variant="link"
                className="h-auto p-0 disabled:text-steel disabled:no-underline disabled:opacity-100"
                disabled={co.cooldown > 0 || phase !== 'code'}
                onClick={() => void co.resend()}
              >
                {co.cooldown > 0 ? fmt('resend_in', { time: `0:${String(co.cooldown).padStart(2, '0')}` }) : WALLET_COPY.resend}
              </Button>
            </>
          )}

          <div aria-live="polite" className="space-y-2">
            {statusText && (
              <p className="flex items-center gap-2 text-sm text-ink">
                {phase === 'link_pending' ? null : phase === 'confirming' ? (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
                ) : (
                  <CheckCircle2 className="h-4 w-4 text-good" aria-hidden />
                )}
                {statusText}
              </p>
            )}
            {phase === 'retry' && <p className="text-sm text-warning">{WALLET_COPY.payment_retry_note}</p>}
            {co.error && <p role="alert" className="text-sm text-destructive">{co.error}</p>}
          </div>
        </DialogScrollBody>

        <DialogScrollFooter className="flex-col pb-[max(1rem,env(safe-area-inset-bottom))] sm:flex-col sm:space-x-0">
          {mode === 'topup' && (phase === 'idle' || phase === 'error') && (
            <Button type="button" disabled={!amountValid} onClick={() => void co.startPayment()}>
              {WALLET_COPY.topup_cta}
            </Button>
          )}
          {phase === 'retry' && (
            <Button type="button" onClick={() => void co.startPayment()}>
              {WALLET_COPY.payment_retry_cta}
            </Button>
          )}
          {mode === 'setup' && (phase === 'idle' || phase === 'sending_code') && (
            <Button
              type="button"
              disabled={!amountValid || !emailValid || phase === 'sending_code'}
              onClick={() => void co.sendCode(emailText.trim())}
            >
              {WALLET_COPY.continue}
            </Button>
          )}
          {mode === 'setup' && phase === 'error' && (
            <Button type="button" onClick={() => void co.startPayment()}>
              {WALLET_COPY.payment_retry_cta}
            </Button>
          )}
          {mode === 'setup' && <p className="text-xs text-steel">{WALLET_COPY.terms_prefix} <a href={WALLET_TERMS_URL} target="_blank" rel="noopener noreferrer" className="text-signal-ink underline">{WALLET_COPY.terms_link}</a>.</p>}
        </DialogScrollFooter>
      </DialogScrollContent>
    </Dialog>
  );
}
