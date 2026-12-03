import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { useTrace } from '@/components/trace/useTrace';
import type { TraceRunDoctype } from '@/services/trace/traceApi';
import { TraceViewer } from './TraceViewer';

/** Trace card for a run page. Renders nothing when the trace API is unavailable so the old views stay. */
export function RunTraceSection({ runName, runDoctype = 'Agent Run' }: { runName: string; runDoctype?: TraceRunDoctype }) {
  const { trace, loading, unavailable } = useTrace(runName, runDoctype);
  if (unavailable) return null;
  return (
    <Card data-testid="run-trace">
      <CardHeader><CardTitle>Trace</CardTitle></CardHeader>
      <CardContent><TraceViewer trace={trace} loading={loading} /></CardContent>
    </Card>
  );
}
