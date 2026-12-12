import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { useIsHufAdmin } from '@/contexts/PermissionsContext';
import { formatUsd } from '@/lib/cost/costLabels';
import { cn } from '@/lib/utils';
import {
  getBillingReconciliation,
  type BillingReconciliation,
  type ReconciliationGroupBy,
} from '@/services/billing/billingApi';

/** Variance above this share of the billed amount is shown as a warning. */
export const VARIANCE_WARN_PCT = 10;

export function formatVariancePct(pct: number | null | undefined): string {
  if (pct == null) return '—';
  return `${pct > 0 ? '+' : ''}${Number(pct.toFixed(1))}%`;
}

export function varianceExceeds(pct: number | null | undefined, threshold = VARIANCE_WARN_PCT): boolean {
  return pct != null && Math.abs(pct) > threshold;
}

const share = (v: number | null | undefined) => (v == null ? 'n/a' : `${Math.round(v * 100)}%`);

function Stat({ label, value, warn }: { label: string; value: string; warn?: boolean }) {
  return (
    <div>
      <dt className="text-eyebrow uppercase text-steel-soft">{label}</dt>
      <dd className={cn('font-mono text-ui-text tabular-nums', warn ? 'text-warning' : 'text-ink')}>{value}</dd>
    </div>
  );
}

/** Analytics card comparing Huf's estimated cost with what the provider billed. Hidden unless enabled. */
export function EstimatedVsBilledCard() {
  const isAdmin = useIsHufAdmin();
  const [groupBy, setGroupBy] = useState<ReconciliationGroupBy>('model');
  const [data, setData] = useState<BillingReconciliation | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!isAdmin) return;
    let cancelled = false;
    setLoading(true);
    getBillingReconciliation({ groupBy })
      .then((d) => !cancelled && setData(d))
      .catch(() => !cancelled && setData(null))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [isAdmin, groupBy]);

  if (!isAdmin || (!loading && (!data || !data.enabled))) return null;
  if (!data || !data.enabled) {
    return <Loader2 className="h-4 w-4 animate-spin text-steel-soft" />;
  }

  const { totals, coverage, calibration, rows, accounts } = data;
  const lastSynced = accounts.map((a) => a.last_synced_at).filter(Boolean).sort().pop();
  const warn = varianceExceeds(totals.variance_pct);

  return (
    <Card data-testid="estimated-vs-billed">
      <CardHeader className="flex flex-row items-start justify-between gap-3 space-y-0">
        <div>
          <CardTitle className="text-base">Estimated vs billed</CardTitle>
          <CardDescription>
            {data.from_date} to {data.to_date}. Last synced {lastSynced ?? 'never'}.
          </CardDescription>
        </div>
        <Select value={groupBy} onValueChange={(v) => setGroupBy(v as ReconciliationGroupBy)}>
          <SelectTrigger className="w-36" aria-label="Group by">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="model">By model</SelectItem>
            <SelectItem value="day">By day</SelectItem>
            <SelectItem value="day_model">By day and model</SelectItem>
          </SelectContent>
        </Select>
      </CardHeader>
      <CardContent className="space-y-4">
        {accounts.length === 0 ? (
          <p className="text-steel">
            No billing account yet. Open a provider on the{' '}
            <Link to="/providers" className="text-signal-ink hover:underline">
              providers page
            </Link>{' '}
            and add its admin key under Billing account to compare estimates with billed amounts.
          </p>
        ) : (
          <>
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Stat label="Estimated (net)" value={formatUsd(totals.estimated_net)} />
              <Stat label="Billed" value={formatUsd(totals.billed)} />
              <Stat label="Variance" value={formatUsd(totals.variance)} warn={warn} />
              <Stat label="Variance %" value={formatVariancePct(totals.variance_pct)} warn={warn} />
            </dl>
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    {groupBy !== 'model' && <TableHead>Day</TableHead>}
                    {groupBy !== 'day' && <TableHead>Model</TableHead>}
                    <TableHead className="text-right">Estimated</TableHead>
                    <TableHead className="text-right">Billed</TableHead>
                    <TableHead className="text-right">Variance</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((r, i) => (
                    <TableRow key={`${r.date}-${r.model}-${i}`}>
                      {groupBy !== 'model' && <TableCell>{r.date}</TableCell>}
                      {groupBy !== 'day' && <TableCell>{r.model ?? 'Unmapped'}</TableCell>}
                      <TableCell className="text-right tabular-nums">{formatUsd(r.estimated_net)}</TableCell>
                      <TableCell className="text-right tabular-nums">{formatUsd(r.billed)}</TableCell>
                      <TableCell
                        className={cn('text-right tabular-nums', varianceExceeds(r.variance_pct) && 'text-warning')}
                      >
                        {formatUsd(r.variance)} ({formatVariancePct(r.variance_pct)})
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
            <div className="space-y-1 text-meta text-steel" data-testid="reconciliation-coverage">
              <p>
                Coverage: {share(coverage.billed_mapped_share)} of billed amounts match a Huf model;{' '}
                {share(coverage.estimated_in_synced_days_share)} of estimated runs fall on synced days (
                {coverage.synced_days} days).
              </p>
              {coverage.unmapped_models.length > 0 && (
                <p>
                  Not matched to a Huf model: {coverage.unmapped_models.map((m) => m.model).join(', ')}.
                </p>
              )}
              <p>Billed data lags up to 24h. Billed totals include non-Huf traffic in the same org/workspace.</p>
              {data.truncated && <p>Only the latest 366 days are estimated.</p>}
              {calibration.map((c) => (
                <p key={c.model} className="text-warning">
                  {c.message}
                </p>
              ))}
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
