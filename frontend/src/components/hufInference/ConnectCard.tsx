import { useState } from 'react';
import { X } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { ConnectWizard, type ConnectResult } from './ConnectWizard';

export type ConnectCardVariant = 'hero' | 'inline' | 'banner';

interface ConnectCardProps {
  variant: ConnectCardVariant;
  onConnected?: (result: ConnectResult) => void;
}

const DISMISS_KEY = 'huf-inference-banner-dismissed';

function readDismissed(): boolean {
  try {
    return localStorage.getItem(DISMISS_KEY) === '1';
  } catch {
    return false;
  }
}

export function ConnectCard({ variant, onConnected }: ConnectCardProps) {
  const [dismissed, setDismissed] = useState(readDismissed);

  if (variant === 'banner') {
    if (dismissed) return null;
    return (
      <div className="flex flex-col gap-2 rounded-xl border border-line bg-panel p-3">
        <div className="flex items-start justify-between gap-2">
          <p className="font-body text-[13px] font-medium text-ink">
            Try HUF Inference: one wallet for every model
          </p>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Dismiss"
            onClick={() => {
              try { localStorage.setItem(DISMISS_KEY, '1'); } catch { /* per-viewer convenience only */ }
              setDismissed(true);
            }}
          >
            <X className="h-3.5 w-3.5" />
          </Button>
        </div>
        <ConnectWizard onConnected={onConnected} />
      </div>
    );
  }

  const hero = variant === 'hero';
  return (
    <div className={`rounded-xl border border-signal/40 bg-signal/5 ${hero ? 'p-5 space-y-3' : 'p-3 space-y-2'}`}>
      <div className="flex items-center gap-2">
        <h3 className={`font-display font-bold text-ink ${hero ? 'text-lg' : 'text-sm'}`}>
          One wallet, any provider
        </h3>
        <Badge>Recommended</Badge>
      </div>
      <p className="font-body text-[13px] text-steel">
        Use Claude, GPT, Gemini and more with a single balance. No API keys to create.
      </p>
      <ConnectWizard onConnected={onConnected} />
      <p className="font-body text-xs text-steel">
        Sign in with a 6-digit email code, then add credit from $5. Pay as you go. No subscription.
      </p>
    </div>
  );
}
