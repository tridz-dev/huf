import { Badge } from '@/components/ui/badge';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { DefinitionRow } from '@/components/executions/RunDetailParts';
import { CostBreakdown, parsePricingSnapshot } from '@/components/executions/CostBreakdown';
import { formatCost, getCostSourceInfo } from '@/lib/cost/costLabels';

export interface RunCostFields {
  cost?: number | null;
  cost_source?: string | null;
  cost_calculation_status?: string | null;
  pricing_snapshot?: unknown;
  model?: string | null;
}

/** The "Cost" and "Cost source" rows of the Tokens & Cost definition list. */
export function RunCostRows({ run }: { run: RunCostFields }) {
  const snapshot = parsePricingSnapshot(run.pricing_snapshot);
  return (
    <>
      <DefinitionRow
        label="Cost"
        value={
          typeof run.cost === 'number' || run.cost_source
            ? formatCost(run.cost, run.cost_source, run.cost_calculation_status)
            : 'Not available'
        }
      />
      <DefinitionRow
        label="Cost source"
        value={
          run.cost_source && !run.pricing_snapshot && run.cost_source === 'provider_reported' ? (
            // Runs recorded before cost sources were tracked were all labelled
            // provider_reported; don't present that as a billed amount.
            <span className="text-steel">Not recorded (older run)</span>
          ) : run.cost_source ? (
            <TooltipProvider>
              <Tooltip>
                <TooltipTrigger asChild>
                  <span>
                    <Badge variant={getCostSourceInfo(run.cost_source).variant}>
                      {getCostSourceInfo(run.cost_source).label}
                    </Badge>
                  </span>
                </TooltipTrigger>
                <TooltipContent>
                  {getCostSourceInfo(run.cost_source, snapshot?.pricing_version).description}
                </TooltipContent>
              </Tooltip>
            </TooltipProvider>
          ) : (
            'Not available'
          )
        }
      />
    </>
  );
}

/** Per-round cost breakdown shown under the Tokens & Cost columns. */
export function RunCostBreakdown({ run }: { run: RunCostFields }) {
  return (
    <div className="mt-4">
      <CostBreakdown snapshot={parsePricingSnapshot(run.pricing_snapshot)} model={run.model} />
    </div>
  );
}
