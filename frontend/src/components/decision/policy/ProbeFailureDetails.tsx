import { describeProbeFailure } from '@/components/decision/policy/deploymentPickers';

/** Toast body for a failed connection test: next step first, raw code behind a disclosure. */
export function ProbeFailureDetails({ code }: { code: string | null | undefined }) {
  const { next, technical } = describeProbeFailure(code);
  return (
    <div className="text-sm">
      <p>{next}</p>
      <details className="mt-1">
        <summary className="cursor-pointer text-steel">Technical details</summary>
        <p className="mt-1 font-mono text-xs break-all">{technical.replace('Technical details: ', '')}</p>
      </details>
    </div>
  );
}
