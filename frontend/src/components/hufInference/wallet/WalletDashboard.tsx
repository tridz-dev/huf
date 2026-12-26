import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Wallet } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { getModels } from '@/services/providerApi';
import { getHufPayments, getHufUsage, microsToUsd, type HufPayment, type UsageRow } from '@/services/hufInferenceApi';
import { PROVIDER_BRANDS, PROVIDER_SHORT_LABELS, ProviderLogo, brandForModel, type ProviderBrand } from '../ProviderLogos';
import { WalletSetupDialog } from '../WalletSetupDialog';
import { useHufWallet } from '../walletStore';
import { HUF_INFERENCE } from '../modelSource';
import { LOW_BALANCE_USD, agentUsageRows, WALLET_COPY, bareModelId, fmt, formatUsd } from '../walletCopy';
import { ReceiptsDialog } from './ReceiptsDialog';

const linkClass = 'text-signal-ink underline underline-offset-2 hover:text-ink';

const monthStart = () => {
  const d = new Date();
  return new Date(d.getFullYear(), d.getMonth(), 1).toISOString().slice(0, 10);
};

/** Connected state of /ai (mockup 02). */
export function WalletDashboard() {
  const { balanceUsd } = useHufWallet();
  const [topup, setTopup] = useState(false);
  const [receipts, setReceipts] = useState(false);
  const [usage, setUsage] = useState<UsageRow[] | null>(null);
  const [payments, setPayments] = useState<HufPayment[]>([]);
  const [modelIds, setModelIds] = useState<string[]>([]);

  const empty = balanceUsd !== null && balanceUsd <= 0;
  const low = balanceUsd !== null && !empty && balanceUsd < LOW_BALANCE_USD;

  useEffect(() => {
    let live = true;
    getHufUsage({ groupBy: 'agent', from: monthStart() })
      .then((r) => live && setUsage(r))
      .catch(() => live && setUsage([]));
    getHufPayments().then((r) => live && setPayments(r)).catch(() => undefined);
    getModels(HUF_INFERENCE)
      .then((r) => live && setModelIds((r as { name: string }[]).map((m) => m.name)))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);

  const spent = useMemo(() => (usage ?? []).reduce((sum, r) => sum + microsToUsd(r.charge_usd_micros), 0), [usage]);
  const added = useMemo(
    () =>
      payments
        .filter((p) => p.status === 'captured' || p.status === 'paid')
        .reduce((sum, p) => sum + microsToUsd(Number(p.credited_usd_micros ?? 0)), 0),
    [payments],
  );
  const topAgents = useMemo(
    () => agentUsageRows(usage ?? []).sort((a, b) => b.charge_usd_micros - a.charge_usd_micros).slice(0, 5),
    [usage],
  );
  const maxCharge = Math.max(1, ...topAgents.map((r) => r.charge_usd_micros));

  const byProvider = useMemo(() => {
    const groups = new Map<ProviderBrand, string[]>();
    for (const id of modelIds) {
      const brand = brandForModel(id);
      if (brand) groups.set(brand, [...(groups.get(brand) ?? []), bareModelId(id)]);
    }
    return PROVIDER_BRANDS.filter((b) => groups.has(b)).map((b) => ({ brand: b, ids: groups.get(b) ?? [] }));
  }, [modelIds]);

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-6 py-6">
      {empty ? (
        <section className="flex flex-col items-center gap-3 rounded-xl border border-line bg-panel/60 p-6 text-center">
          <span className="flex size-10 items-center justify-center rounded-lg bg-signal/10 text-signal">
            <Wallet className="size-5" aria-hidden />
          </span>
          <p className="font-body text-[13px] text-ink-soft">
            {WALLET_COPY.balance_label} <span className="font-display text-ink">{formatUsd(balanceUsd ?? 0)}</span>
          </p>
          <h2 className="font-display text-xl font-semibold text-ink">{WALLET_COPY.empty_title}</h2>
          <p className="max-w-md font-body text-[13px] text-ink-soft">{WALLET_COPY.empty_body}</p>
          <div className="flex flex-wrap justify-center gap-2">
            <Button onClick={() => setTopup(true)}>{fmt('empty_cta', { amount: '$10' })}</Button>
            <Button variant="outline" onClick={() => setReceipts(true)}>{WALLET_COPY.receipts}</Button>
          </div>
        </section>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          <section className="flex flex-col justify-between gap-4 rounded-xl border border-line bg-panel/60 p-5">
            <div>
              <p className="font-mono text-[11px] uppercase tracking-widest text-steel">{WALLET_COPY.balance_label}</p>
              <p className="font-display text-3xl font-semibold text-ink">
                {balanceUsd === null ? '...' : formatUsd(balanceUsd)}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button onClick={() => setTopup(true)}>{WALLET_COPY.recharge}</Button>
              <Button variant="outline" onClick={() => setReceipts(true)}>{WALLET_COPY.receipts}</Button>
              {low ? <Badge variant="pill-warning">{WALLET_COPY.low_balance}</Badge> : <Badge variant="pill-success">{WALLET_COPY.active}</Badge>}
            </div>
          </section>
          <section className="rounded-xl border border-line bg-panel/60 p-5">
            <p className="font-mono text-[11px] uppercase tracking-widest text-steel">{WALLET_COPY.spend_month}</p>
            <p className="font-display text-3xl font-semibold text-ink">{formatUsd(spent)}</p>
            <p className="mt-1 font-body text-[13px] text-ink-soft">
              {usage === null
                ? '...'
                : spent === 0 && added === 0
                  ? WALLET_COPY.spend_empty_note
                  : fmt('spend_of', { added: formatUsd(added), agents: (usage ?? []).length })}
            </p>
          </section>
        </div>
      )}

      <section className="space-y-3" aria-labelledby="wallet-models">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 id="wallet-models" className="font-display text-lg font-semibold text-ink">{WALLET_COPY.models_included}</h3>
          {modelIds.length > 0 && (
            <p className="font-body text-[13px] text-ink-soft">{fmt('models_meta', { n: modelIds.length })}</p>
          )}
        </div>
        <div className="grid grid-cols-1 gap-3 min-[480px]:grid-cols-2 lg:grid-cols-5">
          {byProvider.map(({ brand, ids }) => (
            <div key={brand} className="rounded-xl border border-line bg-panel/60 p-3">
              <div className="mb-2 flex items-center gap-2 text-ink">
                <ProviderLogo brand={brand} size={18} decorative />
                <span className="font-body text-[14px] font-semibold">{PROVIDER_SHORT_LABELS[brand]}</span>
              </div>
              <ul className="space-y-1">
                {ids.map((id) => (
                  <li key={id} className="truncate rounded bg-paper-deep px-2 py-1 font-mono text-[11px] text-ink-soft">{id}</li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>

      <section className="rounded-xl border border-line bg-panel/60 p-5" aria-labelledby="wallet-usage">
        <div className="mb-3 flex items-baseline justify-between gap-2">
          <h3 id="wallet-usage" className="font-display text-lg font-semibold text-ink">{WALLET_COPY.recent_usage}</h3>
          <Link to="/huf-inference/usage" className={`font-body text-[13px] ${linkClass}`}>{WALLET_COPY.usage_view_all}</Link>
        </div>
        {topAgents.length === 0 ? (
          <p className="font-body text-[13px] text-ink-soft">{usage === null ? '...' : WALLET_COPY.recent_usage_empty}</p>
        ) : (
          <ul className="divide-y divide-line">
            {topAgents.map((r) => (
              <li key={r.key} className="grid grid-cols-[minmax(0,10rem)_1fr_auto] items-center gap-3 py-2 font-body text-[13px] text-ink">
                <span className="truncate">{r.key}</span>
                <span className="h-1.5 rounded-full bg-line" aria-hidden>
                  <span className="block h-full rounded-full bg-signal" style={{ width: `${Math.max(4, (r.charge_usd_micros / maxCharge) * 100)}%` }} />
                </span>
                <span className="font-medium">{formatUsd(microsToUsd(r.charge_usd_micros))}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <p className="flex flex-wrap items-center justify-between gap-2 font-body text-[13px] text-ink-soft">
        <button type="button" className={linkClass} onClick={() => setReceipts(true)}>{WALLET_COPY.manage_wallet}</button>
        <span>
          {WALLET_COPY.own_keys_prompt}{' '}
          <Link to="/providers" className={linkClass}>{WALLET_COPY.own_keys_link}</Link>
        </span>
      </p>

      <WalletSetupDialog open={topup} onOpenChange={setTopup} mode="topup" />
      <ReceiptsDialog open={receipts} onOpenChange={setReceipts} />
    </div>
  );
}
