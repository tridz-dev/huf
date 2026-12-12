import { Link } from 'react-router-dom';
import type { TraceSpan } from '@/services/trace/traceApi';
import { formatMs, spanHref } from './buildTree';

export function SpanDetail({ span }: { span: TraceSpan | null }) {
  if (!span) return <p className="text-ui-text text-steel-soft">Select a step to see its details.</p>;
  if (span.redacted) {
    return <p className="text-ui-text text-steel" data-testid="span-redacted">You do not have access to this step.</p>;
  }
  const href = spanHref(span);
  const attrs = Object.entries(span.attrs ?? {});
  return (
    <div className="space-y-3 text-ui-text" data-testid="span-detail">
      <div className="font-[600] text-ink">{span.name}</div>
      <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
        <dt className="text-steel">Kind</dt><dd>{span.kind}</dd>
        {span.status && (<><dt className="text-steel">Status</dt><dd>{span.status}</dd></>)}
        {span.duration_ms != null && (<><dt className="text-steel">Duration</dt><dd>{formatMs(span.duration_ms)}</dd></>)}
        {span.ref && (<><dt className="text-steel">Source</dt><dd>{href ? <Link className="underline" to={href}>{span.ref.doctype} {span.ref.name}</Link> : `${span.ref.doctype} ${span.ref.name}`}</dd></>)}
        {attrs.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-steel">{k}</dt>
            <dd className="break-words">{typeof v === 'object' ? JSON.stringify(v) : String(v)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
