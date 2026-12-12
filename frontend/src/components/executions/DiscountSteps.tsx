import { formatUsd } from '@/lib/cost/costLabels';
import type { DiscountInfo } from '@/lib/cost/costSourceNote';

export interface DiscountSnapshot extends DiscountInfo {
  level?: string | null;
  list_cost?: number | null;
  net_cost?: number | null;
}

interface Step {
  label: string;
  amount: string;
  strong?: boolean;
}

/** List -> (batch 50%) -> discount -> Net, as the rows to show. Empty when no discount was applied. */
export function discountSteps(
  discount: DiscountSnapshot | null | undefined,
  listCost: number | null | undefined,
  /** The rate-based total at standard rates, used to tell whether the batch factor was applied. */
  standardCost?: number | null,
): Step[] {
  if (!discount?.applied) return [];
  const list = discount.list_cost ?? listCost;
  const net = discount.net_cost;
  if (typeof list !== 'number' || typeof net !== 'number') return [];
  const steps: Step[] = [];
  const isBatch = typeof standardCost === 'number' && standardCost > 0 && Math.abs(list / standardCost - 0.5) < 0.02;
  if (isBatch) {
    steps.push({ label: 'List price', amount: formatUsd(standardCost) });
    steps.push({ label: 'After batch (50%)', amount: formatUsd(list) });
  } else {
    steps.push({ label: 'List price', amount: formatUsd(list) });
  }
  const pct = typeof discount.percent === 'number' ? ` (${Number(discount.percent.toFixed(2))}%)` : '';
  const rule = (discount.rule_ref ?? '').split('/')[0].trim();
  const kind = discount.type === 'rates' ? 'Negotiated rates' : 'Discount';
  steps.push({ label: `${kind}${pct}${rule ? ` · ${rule}` : ''}`, amount: `-${formatUsd(Math.max(0, list - net))}` });
  steps.push({ label: 'Net (stored cost)', amount: formatUsd(net), strong: true });
  return steps;
}

export function DiscountSteps({
  discount,
  listCost,
  standardCost,
}: {
  discount: DiscountSnapshot | null | undefined;
  listCost?: number | null;
  standardCost?: number | null;
}) {
  const steps = discountSteps(discount, listCost, standardCost);
  if (steps.length === 0) return null;
  return (
    <ol data-testid="discount-steps" className="space-y-0.5 font-mono text-meta text-ink">
      {steps.map((s, i) => (
        <li key={i} className={`flex justify-between gap-3 ${s.strong ? 'border-t border-line pt-1 font-medium' : ''}`}>
          <span className="text-steel">
            {i > 0 && !s.strong ? '→ ' : ''}
            {s.label}
          </span>
          <span className="tabular-nums">{s.amount}</span>
        </li>
      ))}
    </ol>
  );
}
