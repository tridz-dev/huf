import { useCallback, useEffect, useRef, useState } from 'react';
import {
  completeMockPayment,
  createRechargeOrder,
  getHufRechargeLink,
  hufInferenceErrorMessage,
  microsToUsd,
  requestOtp,
  verifyAndConnect,
  type RechargeOrder,
} from '@/services/hufInferenceApi';
import { openRazorpayCheckout } from '@/lib/payments/razorpayCheckout';
import { toast } from '@/lib/toast';
import { creditFor, DEFAULT_RECHARGE_USD, WALLET_COPY, fmt, formatUsd } from './walletCopy';
import { getWalletState, refreshWallet, waitForBalanceAbove } from './walletStore';

export type CheckoutMode = 'setup' | 'topup';
export type CheckoutPhase =
  | 'idle' | 'sending_code' | 'code' | 'verifying' | 'opening' | 'paying'
  | 'confirming' | 'retry' | 'link_pending' | 'done' | 'error';
export interface CheckoutResult {
  creditUsd: number;
  delayed: boolean;
}

export const RESEND_COOLDOWN_S = 30;

export function useWalletCheckout(mode: CheckoutMode, opts: { initialAmount?: number } = {}) {
  const [amount, setAmount] = useState(opts.initialAmount ?? DEFAULT_RECHARGE_USD);
  const [email, setEmail] = useState('');
  const [phase, setPhase] = useState<CheckoutPhase>('idle');
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<CheckoutResult | null>(null);
  const [cooldown, setCooldown] = useState(0);
  const amountRef = useRef(amount);
  amountRef.current = amount;
  const emailRef = useRef(email);
  emailRef.current = email;
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  useEffect(() => {
    if (cooldown <= 0) return;
    const t = setTimeout(() => setCooldown((c) => c - 1), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);

  const set = useCallback((p: CheckoutPhase) => {
    if (alive.current) setPhase(p);
  }, []);

  const finish = useCallback(
    async (prev: number, order: RechargeOrder | null) => {
      set('confirming');
      const { risen } = await waitForBalanceAbove(prev);
      const amt = amountRef.current;
      const creditUsd = order?.credit_usd_micros ? microsToUsd(order.credit_usd_micros) : creditFor(amt);
      // Toast here, not in the dialog: refreshing the wallet flips the parent view (promo to dashboard)
      // and unmounts the dialog, so an effect inside it would never see the "done" phase.
      if (!risen) toast.success(WALLET_COPY.credit_delayed);
      else toast.success(fmt(mode === 'setup' ? 'toast_ready' : 'toast_topup', { credit: formatUsd(creditUsd) }));
      await refreshWallet();
      if (!alive.current) return;
      setResult({ creditUsd, delayed: !risen });
      setPhase('done');
    },
    [set, mode],
  );

  const startPayment = useCallback(async () => {
    setError(null);
    set('opening');
    const prev = getWalletState().balanceUsd ?? 0;
    let order: RechargeOrder;
    try {
      order = await createRechargeOrder(amountRef.current);
    } catch (e) {
      if ((e as { code?: string })?.code === 'not_supported') {
        try {
          const link = await getHufRechargeLink(amountRef.current);
          window.open(link.url, '_blank', 'noopener');
          set('link_pending');
          await finish(prev, null);
        } catch (err) {
          if (alive.current) {
            setError(hufInferenceErrorMessage(err));
            setPhase('error');
          }
        }
        return;
      }
      if (alive.current) {
        setError(hufInferenceErrorMessage(e));
        setPhase('error');
      }
      return;
    }
    try {
      if (order.mock) {
        await completeMockPayment(order.order_id);
        await finish(prev, order);
        return;
      }
      set('paying');
      const res = await openRazorpayCheckout({
        keyId: order.key_id,
        orderId: order.order_id,
        amount: order.amount,
        currency: order.currency,
        prefillEmail: emailRef.current || undefined,
      });
      if (res.status === 'paid') await finish(prev, order);
      else set('retry');
    } catch {
      set('retry');
    }
  }, [finish, set]);

  const sendCode = useCallback(
    async (addr: string) => {
      setError(null);
      setEmail(addr);
      emailRef.current = addr;
      set('sending_code');
      try {
        await requestOtp(addr);
        if (!alive.current) return;
        setCooldown(RESEND_COOLDOWN_S);
        setPhase('code');
      } catch (e) {
        if (alive.current) {
          setError(hufInferenceErrorMessage(e));
          setPhase('idle');
        }
      }
    },
    [set],
  );

  const verify = useCallback(
    async (code: string) => {
      setError(null);
      set('verifying');
      try {
        await verifyAndConnect(emailRef.current, code);
      } catch (e) {
        if (alive.current) {
          setError(hufInferenceErrorMessage(e));
          setPhase('code');
        }
        return;
      }
      await startPayment();
    },
    [set, startPayment],
  );

  return {
    mode, phase, amount, setAmount, email, setEmail, error, result, cooldown,
    sendCode, verify, startPayment,
    resend: () => sendCode(emailRef.current),
    backToAccount: () => { setError(null); setPhase('idle'); },
  };
}
