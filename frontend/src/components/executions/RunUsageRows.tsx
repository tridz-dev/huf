import { Badge } from '@/components/ui/badge';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { formatCost, getCostSourceInfo } from '@/lib/costLabels';
import { parsePricingSnapshot } from './CostBreakdown';
import { DefinitionRow } from './RunDetailParts';

/** Run fields that describe subscription-backed runs. */
export interface SubscriptionRunFields {
  billing_mode?: 'api' | 'subscription' | 'local' | 'unknown' | null;
  usage_source?: 'provider_reported' | 'estimated' | 'unavailable' | null;
  runtime?: string | null;
  runtime_mode?: string | null;
}

interface RunUsageRowsProps {
  run: SubscriptionRunFields & {
    input_tokens?: number | null;
    output_tokens?: number | null;
    cached_tokens?: number | null;
    cost?: number | null;
    cost_source?: string | null;
    cost_calculation_status?: string | null;
    pricing_snapshot?: string | null;
  };
}

const formatCount = (value: number | null | undefined, unreported: boolean) => {
  if (unreported) return 'Not reported by provider';
  return typeof value === 'number' ? value.toLocaleString() : 'Not available';
};

/** Token and cost rows; subscription runs show billing mode instead of a metered cost. */
export function RunUsageRows({ run }: RunUsageRowsProps) {
  const unreported = run.usage_source === 'unavailable';
  return (
    <>
      <DefinitionRow label="Input" value={formatCount(run.input_tokens, unreported)} />
      <DefinitionRow label="Output" value={formatCount(run.output_tokens, unreported)} />
      <DefinitionRow label="Cached" value={formatCount(run.cached_tokens, unreported)} />
      {run.billing_mode === 'subscription' ? (
        <>
          <DefinitionRow label="Billing" value="Subscription" />
          <DefinitionRow label="Metered cost" value="Not available" />
        </>
      ) : (
        <DefinitionRow
          label="Cost"
          value={
            typeof run.cost === 'number' || run.cost_source
              ? formatCost(run.cost, run.cost_source, run.cost_calculation_status)
              : 'Not available'
          }
        />
      )}
      <DefinitionRow label="Cost source" value={<CostSourceValue run={run} />} />
    </>
  );
}

function CostSourceValue({ run }: { run: RunUsageRowsProps['run'] }) {
  if (!run.cost_source) return <>Not available</>;
  if (!run.pricing_snapshot && run.cost_source === 'provider_reported') {
    // Runs recorded before cost sources were tracked were all labelled
    // provider_reported; don't present that as a billed amount.
    return <span className="text-steel">Not recorded (older run)</span>;
  }
  const info = getCostSourceInfo(
    run.cost_source,
    parsePricingSnapshot(run.pricing_snapshot)?.pricing_version,
  );
  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <span>
            <Badge variant={info.variant}>{info.label}</Badge>
          </span>
        </TooltipTrigger>
        <TooltipContent>{info.description}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}
