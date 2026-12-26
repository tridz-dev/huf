import { useState } from 'react';
import { Check } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  hufInferenceErrorMessage,
  requestOtp,
  verifyAndConnect,
} from '@/services/hufInferenceApi';

type Step = 'email' | 'code' | 'connected';

export interface ConnectResult {
  connected: true;
  models: number;
}

interface ConnectWizardProps {
  onConnected?: (result: ConnectResult) => void;
}

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function ConnectWizard({ onConnected }: ConnectWizardProps) {
  const [step, setStep] = useState<Step>('email');
  const [email, setEmail] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [models, setModels] = useState(0);

  const sendCode = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!EMAIL_RE.test(email.trim()) || busy) return;
    setBusy(true);
    setError(null);
    try {
      await requestOtp(email.trim());
      setStep('code');
    } catch (err) {
      setError(hufInferenceErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const verify = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (code.length !== 6 || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await verifyAndConnect(email.trim(), code);
      setModels(result.models);
      setStep('connected');
      onConnected?.(result);
    } catch (err) {
      setError(hufInferenceErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  if (step === 'connected') {
    return (
      <p className="flex items-center gap-2 font-body text-[13px] font-medium text-ink">
        <Check className="h-4 w-4 text-good" />
        {`Connected. ${models} models ready.`}
      </p>
    );
  }

  return (
    <div className="space-y-2">
      {step === 'email' ? (
        <form onSubmit={sendCode} className="flex flex-col gap-2 sm:flex-row">
          <Label htmlFor="huf-inference-email" className="sr-only">Email</Label>
          <Input
            id="huf-inference-email"
            type="email"
            autoComplete="email"
            placeholder="you@company.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
          <Button type="submit" disabled={busy || !EMAIL_RE.test(email.trim())}>
            Continue with email
          </Button>
        </form>
      ) : (
        <form onSubmit={verify} className="space-y-2">
          <p className="font-body text-[13px] text-steel">{`We sent a 6-digit code to ${email.trim()}.`}</p>
          <div className="flex flex-col gap-2 sm:flex-row">
            <Label htmlFor="huf-inference-code" className="sr-only">6-digit code</Label>
            <Input
              id="huf-inference-code"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              placeholder="123456"
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
            />
            <Button type="submit" disabled={busy || code.length !== 6}>Verify</Button>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => { setStep('email'); setCode(''); setError(null); }}
          >
            Use a different email
          </Button>
        </form>
      )}
      {error && (
        <p role="alert" className="font-body text-[13px] text-destructive">{error}</p>
      )}
    </div>
  );
}
