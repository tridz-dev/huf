/**
 * DeskAiArtifactView - typed renderers for the DeskAI live canvas.
 *
 * Only allowlisted, validated fields reach the DOM, always as text. A Studio
 * preview is a same-origin route in a sandboxed iframe, never model HTML.
 * Accepting and publishing stay in the Desk review card; the canvas only shows
 * what was proposed and links to the reviewed target.
 */
import { useState, type ReactNode } from 'react';
import { AlertCircle, ExternalLink, Inbox, Loader2, Lock } from 'lucide-react';
import { cn } from '@/lib/utils';
import { deskFormUrl } from '@/components/chat/frappe-views/frappeDeskUrl';
import {
  DENIED_CODES,
  parseDeskAiArtifact,
  type DeskAiArtifact,
  type DeskAiTarget,
  type Scalar,
} from './deskAiArtifact';

const FOCUS = 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-paper'
export const FOCUS_INSET = 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring';;
const TOUCH = 'min-h-11 min-w-11';

export type DeskAiNoticeVariant = 'loading' | 'empty' | 'error' | 'denied';

const NOTICE_ICON = { loading: Loader2, empty: Inbox, error: AlertCircle, denied: Lock };

export function DeskAiNotice({
  variant,
  title,
  message,
  onRetry,
}: {
  variant: DeskAiNoticeVariant;
  title: string;
  message?: string;
  onRetry?: () => void;
}) {
  const Icon = NOTICE_ICON[variant];
  return (
    <div
      role={variant === 'error' || variant === 'denied' ? 'alert' : 'status'}
      data-testid={`deskai-canvas-${variant}`}
      className="flex flex-col items-center gap-2 p-8 text-center"
    >
      <Icon
        aria-hidden="true"
        className={cn('size-6 text-steel-soft', variant === 'loading' && 'animate-spin motion-reduce:animate-none')}
      />
      <div className={cn('flex flex-col items-center gap-3', onRetry && 'sm:flex-row sm:justify-center')}>
        <div className="flex flex-col items-center gap-1">
          <h3 className="text-body-text font-medium text-ink">{title}</h3>
          {message && <p className="max-w-[44ch] text-pretty text-ui-text text-steel">{message}</p>}
        </div>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className={cn(TOUCH, 'shrink-0 rounded border border-line px-4 text-ui-text font-medium text-ink hover:bg-muted', FOCUS)}
          >
            Try again
          </button>
        )}
      </div>
    </div>
  );
}

function Section({ title, children }: { title?: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3 p-4" aria-label={title}>
      {children}
    </section>
  );
}

function TargetBar({ target, state }: { target?: DeskAiTarget; state?: string }) {
  if (!target) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-micro text-steel">
      <span className="font-mono">
        {target.doctype} - {target.docname}
      </span>
      <span>Revision {target.revision}</span>
      {state && (
        <span
          className={cn(
            'rounded border px-1.5 py-0.5 font-mono text-meta uppercase',
            state === 'stale' ? 'border-destructive text-destructive' : 'border-line text-steel'
          )}
        >
          {state === 'pending' ? 'Pending review' : state === 'stale' ? 'Stale - reload' : 'Accepted'}
        </span>
      )}
      <a
        href={deskFormUrl(target.doctype, target.docname)}
        target="_blank"
        rel="noopener noreferrer"
        className={cn('inline-flex items-center gap-1 rounded text-primary underline-offset-2 hover:underline', 'min-h-11', FOCUS)}
      >
        Review in Desk <ExternalLink aria-hidden="true" className="size-3" />
      </a>
    </div>
  );
}

function show(value: Scalar): string {
  if (value === null) return '-';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  return String(value);
}

function DraftDiff({ artifact }: { artifact: Extract<DeskAiArtifact, { kind: 'draft_diff' }> }) {
  return (
    <Section title="Draft changes">
      <TargetBar target={artifact.target} state={artifact.state} />
      <ul className="flex flex-col gap-3">
        {artifact.changes.map((change, index) => (
          <li key={index} className="rounded border border-line">
            <p className="border-b border-line px-3 py-1.5 text-micro font-medium text-ink">{change.label}</p>
            <dl className="grid gap-px bg-line sm:grid-cols-2">
              <div className="bg-paper p-3">
                <dt className="font-mono text-meta uppercase text-steel">Before</dt>
                <dd className="mt-1 whitespace-pre-wrap break-words text-ui-text text-steel line-through decoration-steel-soft">
                  {change.before ?? 'Empty'}
                </dd>
              </div>
              <div className="bg-paper p-3">
                <dt className="font-mono text-meta uppercase text-steel">After</dt>
                <dd className="mt-1 whitespace-pre-wrap break-words text-ui-text text-ink">{change.after || 'Empty'}</dd>
              </div>
            </dl>
          </li>
        ))}
      </ul>
      <p className="text-micro text-steel">
        Accepting a draft and publishing it are separate steps. Both are confirmed in the Desk review card.
      </p>
    </Section>
  );
}

function RecordView({ artifact }: { artifact: Extract<DeskAiArtifact, { kind: 'record' }> }) {
  return (
    <Section title="Record">
      <TargetBar target={artifact.target} />
      <dl className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-x-4 gap-y-2 text-ui-text">
        {artifact.fields.map((field, index) => (
          <div key={index} className="contents">
            <dt className="text-steel">{field.label}</dt>
            <dd className="break-words text-ink">{show(field.value)}</dd>
          </div>
        ))}
      </dl>
    </Section>
  );
}

function ReportResult({ artifact }: { artifact: Extract<DeskAiArtifact, { kind: 'report_result' }> }) {
  if (artifact.rows.length === 0) {
    return (
      <Section title="Report result">
        <TargetBar target={artifact.target} />
        <DeskAiNotice variant="empty" title="No rows" message="The report returned nothing for these filters." />
      </Section>
    );
  }
  return (
    <Section title="Report result">
      <TargetBar target={artifact.target} />
      <div className="overflow-x-auto rounded border border-line" tabIndex={0} role="region" aria-label="Report rows">
        <table className="w-full min-w-max border-collapse text-left text-ui-text">
          <thead className="bg-muted text-micro text-steel">
            <tr>
              {artifact.columns.map((column, index) => (
                <th key={index} scope="col" className="px-3 py-2 font-medium">
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {artifact.rows.map((row, r) => (
              <tr key={r} className="border-t border-line">
                {row.map((cell, c) => (
                  <td key={c} className="px-3 py-2 text-ink">
                    {show(cell)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {artifact.truncated && <p className="text-micro text-steel">Showing the first {artifact.rows.length} rows.</p>}
    </Section>
  );
}

function StudioPreview({ artifact }: { artifact: Extract<DeskAiArtifact, { kind: 'studio_preview' }> }) {
  const [loaded, setLoaded] = useState(false);
  return (
    <Section title="Studio preview">
      <TargetBar target={artifact.target} />
      <div className="relative min-h-[320px] overflow-hidden rounded border border-line bg-white">
        {!loaded && (
          <div className="absolute inset-0 flex items-center justify-center bg-paper" data-testid="deskai-preview-loading">
            <Loader2 aria-hidden="true" className="size-5 animate-spin text-steel motion-reduce:animate-none" />
            <span className="sr-only">Loading preview</span>
          </div>
        )}
        <iframe
          title={artifact.title ? `Preview of ${artifact.title}` : 'Studio preview'}
          src={artifact.url}
          sandbox="allow-scripts"
          referrerPolicy="no-referrer"
          loading="lazy"
          onLoad={() => setLoaded(true)}
          className="h-[60vh] min-h-[320px] w-full border-0"
        />
      </div>
      <a
        href={artifact.url}
        target="_blank"
        rel="noopener noreferrer"
        className={cn('inline-flex w-fit items-center gap-1 rounded text-ui-text text-primary hover:underline', 'min-h-11', FOCUS)}
      >
        Open preview in a new tab <ExternalLink aria-hidden="true" className="size-3" />
      </a>
    </Section>
  );
}

function ErrorView({
  artifact,
  onRetry,
}: {
  artifact: Extract<DeskAiArtifact, { kind: 'error' }>;
  onRetry?: () => void;
}) {
  const denied = DENIED_CODES.has(artifact.code);
  return (
    <DeskAiNotice
      variant={denied ? 'denied' : 'error'}
      title={denied ? 'This action is not permitted' : 'DeskAI could not finish'}
      message={artifact.message}
      onRetry={artifact.retryable ? onRetry : undefined}
    />
  );
}

export function DeskAiArtifactView({
  content,
  conversation,
  onRetry,
}: {
  /** JSON body of the persisted artifact row. */
  content: string;
  /** Conversation recorded on the persisted row. */
  conversation?: string;
  onRetry?: () => void;
}) {
  const parsed = parseDeskAiArtifact(content);
  if (!parsed.ok) {
    return <DeskAiNotice variant="error" title="This canvas item cannot be shown" message={parsed.message} />;
  }
  const { artifact } = parsed;
  if (conversation && artifact.conversation !== conversation) {
    return (
      <DeskAiNotice
        variant="denied"
        title="This item belongs to another conversation"
        message="It is not shown here so it cannot be mistaken for the current work."
      />
    );
  }
  switch (artifact.kind) {
    case 'draft_diff':
      return <DraftDiff artifact={artifact} />;
    case 'record':
      return <RecordView artifact={artifact} />;
    case 'report_result':
      return <ReportResult artifact={artifact} />;
    case 'studio_preview':
      return <StudioPreview artifact={artifact} />;
    default:
      return <ErrorView artifact={artifact} onRetry={onRetry} />;
  }
}
