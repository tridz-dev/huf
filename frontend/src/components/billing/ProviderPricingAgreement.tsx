import { useEffect, useState } from 'react';
import { Loader2, Plus, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Textarea } from '@/components/ui/textarea';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import {
  getPricingAgreement,
  getProviderModelNames,
  savePricingAgreement,
  type AgreementType,
  type DiscountRow,
  type PricingAgreement,
} from '@/services/billing/providerPricingApi';

const num = (v: string): number | null => (v === '' ? null : Number(v));
const show = (v: number | null | undefined) => (v == null ? '' : String(v));
const ALL_MODELS = '__all__';

const RATE_INPUTS = [
  ['input_per_1m', 'Input per 1M'],
  ['output_per_1m', 'Output per 1M'],
  ['cached_input_per_1m', 'Cache read per 1M'],
  ['cache_write_per_1m', 'Cache write per 1M'],
] as const;

function RowEditor({
  row,
  models,
  onChange,
  onRemove,
}: {
  row: DiscountRow;
  models: string[];
  onChange: (patch: Partial<DiscountRow>) => void;
  onRemove: () => void;
}) {
  const rates = row.discount_type === 'Negotiated rates';
  return (
    <div className="space-y-2 rounded-md border border-line p-2.5" data-testid="discount-row">
      <div className="flex flex-wrap items-end gap-2">
        <div className="min-w-[10rem] flex-1 space-y-1">
          <Label>Model</Label>
          <Select value={row.ai_model || ALL_MODELS} onValueChange={(v) => onChange({ ai_model: v === ALL_MODELS ? null : v })}>
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL_MODELS}>All models</SelectItem>
              {models.map((m) => (
                <SelectItem key={m} value={m}>
                  {m}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="w-40 space-y-1">
          <Label>Type</Label>
          <Select value={row.discount_type} onValueChange={(v) => onChange({ discount_type: v as DiscountRow['discount_type'] })}>
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="Percent">Percent</SelectItem>
              <SelectItem value="Negotiated rates">Negotiated rates</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <Button type="button" variant="ghost" size="sm" onClick={onRemove} aria-label="Remove discount row">
          <Trash2 className="h-4 w-4" />
        </Button>
      </div>
      {rates ? (
        <div className="grid grid-cols-2 gap-2">
          {RATE_INPUTS.map(([k, label]) => (
            <div key={k} className="space-y-1">
              <Label>{label} (USD)</Label>
              <Input type="number" min="0" step="any" value={show(row[k])} onChange={(e) => onChange({ [k]: num(e.target.value) })} />
            </div>
          ))}
          <p className="col-span-2 text-meta text-steel-soft">
            Standard-tier rates. For batch jobs the batch discount applies on top.
          </p>
        </div>
      ) : (
        <div className="w-40 space-y-1">
          <Label>Discount (%)</Label>
          <Input type="number" min="0" max="100" step="any" value={show(row.percent)} onChange={(e) => onChange({ percent: num(e.target.value) })} />
        </div>
      )}
      <div className="grid grid-cols-2 gap-2">
        <div className="space-y-1">
          <Label>Valid from</Label>
          <Input type="date" value={row.valid_from ?? ''} onChange={(e) => onChange({ valid_from: e.target.value || null })} />
        </div>
        <div className="space-y-1">
          <Label>Valid to</Label>
          <Input type="date" value={row.valid_to ?? ''} onChange={(e) => onChange({ valid_to: e.target.value || null })} />
        </div>
      </div>
    </div>
  );
}

/** Negotiated pricing for a saved provider: a discount applied to the cost Huf stores for new runs. */
export function ProviderPricingAgreement({ provider }: { provider: string }) {
  const [agreement, setAgreement] = useState<PricingAgreement | null>(null);
  const [models, setModels] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getPricingAgreement(provider)
      .then((a) => !cancelled && setAgreement(a))
      .catch(() => !cancelled && setLoadError(true));
    getProviderModelNames(provider)
      .then((m) => !cancelled && setModels(m))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [provider]);

  if (loadError) return null;
  if (!agreement) return <Loader2 className="h-4 w-4 animate-spin text-steel-soft" />;

  const patch = (p: Partial<PricingAgreement>) => setAgreement({ ...agreement, ...p });
  const patchRow = (i: number, p: Partial<DiscountRow>) =>
    patch({ discounts: agreement.discounts.map((r, j) => (j === i ? { ...r, ...p } : r)) });

  const save = async () => {
    setSaving(true);
    try {
      await savePricingAgreement(provider, agreement);
      toast.success('Pricing agreement saved. It applies to new runs only.');
    } catch (e) {
      toast.error(getFrappeErrorMessage(e) || "Couldn't save the pricing agreement");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-3 rounded-md border p-3" data-testid="pricing-agreement">
      <Label>Pricing agreement</Label>
      <p className="text-meta text-steel-soft">
        Record a negotiated discount so the cost Huf stores matches your agreement. It applies to new runs only. Custom
        model prices are never discounted again.
      </p>
      <div className="grid grid-cols-2 gap-2">
        <div className="space-y-1">
          <Label>Discount</Label>
          <Select value={agreement.discount_type} onValueChange={(v) => patch({ discount_type: v as AgreementType })}>
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="None">None</SelectItem>
              <SelectItem value="Percent">Percent off list price</SelectItem>
              <SelectItem value="Negotiated rates">Negotiated rates</SelectItem>
            </SelectContent>
          </Select>
        </div>
        {agreement.discount_type === 'Percent' && (
          <div className="space-y-1">
            <Label>Discount (%)</Label>
            <Input
              type="number"
              min="0"
              max="100"
              step="any"
              value={show(agreement.discount_percent)}
              onChange={(e) => patch({ discount_percent: num(e.target.value) })}
            />
          </div>
        )}
      </div>
      {agreement.discount_type !== 'None' && (
        <>
          <div className="grid grid-cols-2 gap-2">
            <div className="space-y-1">
              <Label>Valid from</Label>
              <Input type="date" value={agreement.valid_from ?? ''} onChange={(e) => patch({ valid_from: e.target.value || null })} />
            </div>
            <div className="space-y-1">
              <Label>Valid to</Label>
              <Input type="date" value={agreement.valid_to ?? ''} onChange={(e) => patch({ valid_to: e.target.value || null })} />
            </div>
          </div>
          <div className="flex items-start gap-2">
            <Checkbox
              id="discount_provider_reported"
              checked={!!agreement.apply_discount_to_provider_reported}
              onCheckedChange={(c) => patch({ apply_discount_to_provider_reported: c === true ? 1 : 0 })}
            />
            <Label htmlFor="discount_provider_reported" weight="normal" className="cursor-pointer">
              Also discount amounts the provider reports (usually already net, so leave off)
            </Label>
          </div>
          <div className="space-y-2">
            <Label>Per-model discounts</Label>
            {agreement.discounts.map((row, i) => (
              <RowEditor
                key={row.name ?? i}
                row={row}
                models={models}
                onChange={(p) => patchRow(i, p)}
                onRemove={() => patch({ discounts: agreement.discounts.filter((_, j) => j !== i) })}
              />
            ))}
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => patch({ discounts: [...agreement.discounts, { discount_type: 'Percent' }] })}
            >
              <Plus className="mr-1.5 h-3.5 w-3.5" /> Add discount row
            </Button>
          </div>
        </>
      )}
      <div className="space-y-1">
        <Label>Committed-use note</Label>
        <Textarea
          rows={2}
          value={agreement.committed_use_note ?? ''}
          placeholder="For your records, for example a spend commitment. Not used in cost calculations."
          onChange={(e) => patch({ committed_use_note: e.target.value })}
        />
      </div>
      <Button type="button" size="sm" onClick={save} disabled={saving}>
        {saving ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : null}
        Save pricing agreement
      </Button>
    </div>
  );
}
