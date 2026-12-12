import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';

/** Quiet note under an answer when a Mandatory source was skipped: "Skipped <source>: <reason>", linked to the source. */
export function SkippedSourcesNote({ skipped }: { skipped: { source: string; reason: string }[] }) {
  if (!skipped.length) return null;
  return (
    <ul className="flex w-full flex-col gap-1" data-testid="skipped-sources-note">
      {skipped.map((k) => (
        <li key={k.source} className="flex flex-wrap items-center gap-2 text-xs text-steel">
          <Badge variant="pill-warning">Skipped</Badge>
          <Link to={`/knowledge/${encodeURIComponent(k.source)}`} className="text-ink underline-offset-2 hover:underline">{k.source}</Link>
          {k.reason && <span>{k.reason}</span>}
        </li>
      ))}
    </ul>
  );
}
