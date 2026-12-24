import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Coins, KeyRound, Layers, Plug, Wallet } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { ProviderLogoRow } from '../ProviderLogos';
import { WalletSetupDialog } from '../WalletSetupDialog';
import { DEFAULT_RECHARGE_USD, WALLET_TERMS_URL, WALLET_COPY, fmt, minRechargeUsd } from '../walletCopy';
import { useRechargeTerms } from '../rechargeTerms';

const FEATURES = [
  { icon: Layers, title: 'feature_models_title', body: 'feature_models_body' },
  { icon: Coins, title: 'feature_payg_title', body: 'feature_payg_body' },
  { icon: KeyRound, title: 'feature_nokeys_title', body: 'feature_nokeys_body' },
  { icon: Plug, title: 'feature_everywhere_title', body: 'feature_everywhere_body' },
] as const;

const STEPS = [
  { title: 'how_1_title', body: 'how_1_body' },
  { title: 'how_2_title', body: 'how_2_body' },
  { title: 'how_3_title', body: 'how_3_body' },
] as const;


/** Not-connected state of /ai. Providers are decorative here: their names sit next to the logos. */
export function WalletLanding({ onComplete }: { onComplete?: () => void }) {
  const [open, setOpen] = useState(false);
  const terms = useRechargeTerms();
  const vars = { recommended: `$${DEFAULT_RECHARGE_USD}`, min: `$${minRechargeUsd(terms)}` };
  const nomin = !terms;
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-10 py-8">
      <section className="flex flex-col items-center gap-4 text-center">
        <Badge variant="pill-info" className="gap-1">
          <Wallet className="h-3.5 w-3.5" aria-hidden />
          {WALLET_COPY.brand}
        </Badge>
        <h2 className="whitespace-pre-line font-display text-3xl font-semibold text-ink sm:text-4xl">
          {WALLET_COPY.landing_title}
        </h2>
        <p className="max-w-lg font-body text-[15px] text-ink-soft">{WALLET_COPY.landing_sub}</p>
        <Button size="lg" onClick={() => setOpen(true)}>{WALLET_COPY.landing_cta}</Button>
        <p className="font-body text-[13px] text-ink-soft">{fmt(nomin ? 'landing_hint_nomin' : 'landing_hint', vars)}</p>
        <ProviderLogoRow showNames />
      </section>

      <section className="grid grid-cols-2 gap-3 sm:gap-4">
        {FEATURES.map(({ icon: Icon, title, body }) => (
          <div key={title} className="rounded-xl border border-line bg-panel/60 p-4">
            <Icon className="mb-2 size-5 text-signal" aria-hidden />
            <h3 className="font-body text-[14px] font-semibold text-ink">{WALLET_COPY[title]}</h3>
            <p className="mt-1 font-body text-[13px] text-ink-soft">{WALLET_COPY[body]}</p>
          </div>
        ))}
      </section>

      <section aria-labelledby="wallet-how" className="space-y-3">
        <h3 id="wallet-how" className="font-display text-lg font-semibold text-ink">{WALLET_COPY.how_title}</h3>
        <ol className="flex flex-col gap-3 sm:flex-row sm:gap-4">
          {STEPS.map((s, i) => (
            <li key={s.title} className="flex flex-1 items-start gap-3 rounded-xl border border-line p-4">
              <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-[color-mix(in_srgb,var(--signal)_14%,transparent)] text-xs font-semibold text-signal-ink">
                {i + 1}
              </span>
              <div>
                <p className="font-body text-[14px] font-medium text-ink">{WALLET_COPY[s.title]}</p>
                <p className="font-body text-[13px] text-ink-soft">{fmt(nomin && s.body === 'how_2_body' ? 'how_2_body_nomin' : s.body, vars)}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <p className="text-center font-body text-[13px] text-ink-soft">
        {WALLET_COPY.own_keys_prompt}{' '}
        <Link to="/providers" className="text-signal-ink underline underline-offset-2">{WALLET_COPY.own_keys_link}</Link>
        <br />
        {WALLET_COPY.terms_prefix}{' '}
        <a href={WALLET_TERMS_URL} target="_blank" rel="noopener noreferrer" className="text-signal-ink underline underline-offset-2">{WALLET_COPY.terms_link}</a>.
      </p>

      <WalletSetupDialog
        open={open}
        onOpenChange={setOpen}
        mode="setup"
        initialAmount={DEFAULT_RECHARGE_USD}
        onComplete={onComplete}
      />
    </div>
  );
}
