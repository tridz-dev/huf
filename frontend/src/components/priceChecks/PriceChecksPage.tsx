import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { PageFrame } from '@/layouts/PageFrame';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { linkRoutes } from '@/lib/link-routes';
import {
  acknowledgeDiscrepancies,
  getPriceCheckSettings,
  listDiscrepancies,
  type DiscrepancyStatus,
  type PriceCheckSettings,
  type PriceDiscrepancy,
} from '@/services/billing/priceChecksApi';
import { PriceSettingsCard } from './PriceSettingsCard';
import { differenceLabel, fieldLabel, formatRate, sourceLabel } from './discrepancyLabels';

type StatusFilter = 'active' | DiscrepancyStatus;

const STATUS_VARIANT = { Open: 'pill-warning', Acknowledged: 'pill-neutral', Resolved: 'pill-success' } as const;

function SettingsSummary({ settings }: { settings: PriceCheckSettings | null }) {
  if (!settings) return null;
  const on = settings.price_check_enabled !== 0;
  return (
    <p className="text-meta text-steel" data-testid="price-check-settings">
      {on ? 'Price checks are on' : 'Price checks are off'} · tolerance {settings.price_check_tolerance_pct ?? 5}% and $
      {settings.price_check_tolerance_abs ?? 0.01} per 1M tokens · looks back {settings.price_check_lookback_days ?? 30}{' '}
      days. Change these on the{' '}
      <a className="text-signal-ink hover:underline" href="/app/agent-settings" target="_blank" rel="noreferrer">
        Agent Settings form
      </a>
      .
    </p>
  );
}

/** System Manager page listing where the active price for a model disagrees with another price list. */
export function PriceChecksPage() {
  const [rows, setRows] = useState<PriceDiscrepancy[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<StatusFilter>('active');
  const [settings, setSettings] = useState<PriceCheckSettings | null>(null);
  const [acking, setAcking] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setRows(await listDiscrepancies(filter === 'active' ? {} : { status: filter }));
    } catch (e) {
      setError(getFrappeErrorMessage(e) || "Couldn't load price checks");
    } finally {
      setLoading(false);
    }
  }, [filter]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    getPriceCheckSettings().then(setSettings).catch(() => setSettings(null));
  }, []);

  const acknowledge = async (names: string[], key: string) => {
    setAcking(key);
    try {
      const done = await acknowledgeDiscrepancies(names);
      toast.success(done.length === 1 ? 'Price check acknowledged' : `${done.length} price checks acknowledged`);
      await load();
    } catch (e) {
      toast.error(getFrappeErrorMessage(e) || "Couldn't acknowledge");
    } finally {
      setAcking(null);
    }
  };

  const openRows = rows.filter((r) => r.status === 'Open');

  return (
    <PageFrame
      title="Price checks"
      meta={loading ? undefined : `${rows.length} ${rows.length === 1 ? 'difference' : 'differences'}`}
      actions={
        <div className="flex items-center gap-2">
          <Select value={filter} onValueChange={(v) => setFilter(v as StatusFilter)}>
            <SelectTrigger className="w-auto min-w-[12rem]" aria-label="Status">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="active">Open and acknowledged</SelectItem>
              <SelectItem value="Open">Open</SelectItem>
              <SelectItem value="Acknowledged">Acknowledged</SelectItem>
              <SelectItem value="Resolved">Resolved</SelectItem>
            </SelectContent>
          </Select>
          {openRows.length > 1 && (
            <Button
              variant="outline"
              size="sm"
              disabled={acking !== null}
              onClick={() => acknowledge(openRows.map((r) => r.name), 'all')}
            >
              Acknowledge all
            </Button>
          )}
        </div>
      }
    >
      <div className="space-y-3 p-4">
        <p className="text-meta text-steel">
          Prices from the active list differ from another list. Review the model and set a custom price if needed.
        </p>
        <SettingsSummary settings={settings} />
        <PriceSettingsCard />
        {loading ? (
          <div className="flex items-center gap-2 py-8 text-steel-soft">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading…
          </div>
        ) : error ? (
          <p className="py-8 text-destructive">{error}</p>
        ) : rows.length === 0 ? (
          <p className="py-8 text-steel">No price differences found.</p>
        ) : (
          <div className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Model</TableHead>
                  <TableHead>Price</TableHead>
                  <TableHead>Active list</TableHead>
                  <TableHead>Other list</TableHead>
                  <TableHead>Difference</TableHead>
                  <TableHead>Last seen</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((r) => (
                  <TableRow key={r.name} data-testid="price-check-row">
                    <TableCell>
                      <Link to={linkRoutes.aiModel(r.ai_model)} className="text-signal-ink hover:underline">
                        {r.ai_model}
                      </Link>
                    </TableCell>
                    <TableCell>{fieldLabel(r.field)}</TableCell>
                    <TableCell>
                      {sourceLabel(r.active_source)} · {formatRate(r.active_rate)}
                    </TableCell>
                    <TableCell>
                      {sourceLabel(r.other_source)} · {formatRate(r.other_rate)}
                    </TableCell>
                    <TableCell>{differenceLabel(r)}</TableCell>
                    <TableCell>{r.last_seen ?? '—'}</TableCell>
                    <TableCell>
                      <Badge variant={STATUS_VARIANT[r.status]}>{r.status}</Badge>
                    </TableCell>
                    <TableCell className="text-right">
                      {r.status === 'Open' && (
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={acking !== null}
                          onClick={() => acknowledge([r.name], r.name)}
                        >
                          {acking === r.name ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Acknowledge'}
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </div>
    </PageFrame>
  );
}

export default PriceChecksPage;
