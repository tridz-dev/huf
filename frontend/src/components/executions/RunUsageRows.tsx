import { DefinitionRow } from './RunDetailParts';

/** Run fields that describe subscription-backed runs. */
export interface SubscriptionRunFields {
  billing_mode?: 'api' | 'subscription' | 'local' | 'unknown' | null;
  usage_source?: 'provider_reported' | 'estimated' | 'unavailable' | null;
  runtime?: string | null;
  runtime_mode?: string | null;
}

interface RunUsageRowsProps {
  /** Skip the metered cost row for non-subscription runs when the caller renders cost itself. */
  omitMeteredCost?: boolean;
  run: SubscriptionRunFields & {
    input_tokens?: number | null;
    output_tokens?: number | null;
    cached_tokens?: number | null;
    cost?: number | null;
  };
}

const formatCount = (value: number | null | undefined, unreported: boolean) => {
  if (unreported) return 'Not reported by provider';
  return typeof value === 'number' ? value.toLocaleString() : 'Not available';
};

/** Token and cost rows; subscription runs show billing mode instead of a metered cost. */
export function RunUsageRows({ run, omitMeteredCost = false }: RunUsageRowsProps) {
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
      ) : omitMeteredCost ? null : (
        <DefinitionRow
          label="Cost"
          value={typeof run.cost === 'number' ? `$${run.cost.toFixed(6)}` : 'Not available'}
        />
      )}
    </>
  );
}
