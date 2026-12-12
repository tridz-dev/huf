import { useEffect, useState } from 'react';
import { Badge } from '@/components/ui/badge';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { useIsHufAdmin } from '@/contexts/PermissionsContext';
import { getModelDiscrepancies, type PriceDiscrepancy } from '@/services/billing/priceChecksApi';
import { differenceLabel, fieldLabel, formatRate, sourceLabel } from './discrepancyLabels';

/** "Price lists disagree" badge for a model's price panel. Shown to admins only; errors hide it. */
export function ModelDiscrepancyBadge({ modelName }: { modelName: string }) {
  const isAdmin = useIsHufAdmin();
  const [rows, setRows] = useState<PriceDiscrepancy[]>([]);

  useEffect(() => {
    if (!isAdmin) return;
    let cancelled = false;
    getModelDiscrepancies(modelName)
      .then((r) => !cancelled && setRows(r))
      .catch(() => !cancelled && setRows([]));
    return () => {
      cancelled = true;
    };
  }, [modelName, isAdmin]);

  if (!isAdmin || rows.length === 0) return null;
  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <span data-testid="price-lists-disagree">
            <Badge variant="pill-warning">Price lists disagree</Badge>
          </span>
        </TooltipTrigger>
        <TooltipContent className="max-w-sm space-y-1">
          {rows.map((r) => (
            <p key={r.name}>
              {fieldLabel(r.field)}: {sourceLabel(r.active_source)} {formatRate(r.active_rate)} vs{' '}
              {sourceLabel(r.other_source)} {formatRate(r.other_rate)} ({differenceLabel(r)})
            </p>
          ))}
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}
