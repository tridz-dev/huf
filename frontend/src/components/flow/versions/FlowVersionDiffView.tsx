import type { FlowVersionDiff } from './flowVersion.types';

interface Props {
  diff: FlowVersionDiff;
  /** Step id -> readable name, when known. */
  stepName?: (id: string) => string | undefined;
}

/** A step-level summary of what differs between two versions. */
/** Fields that only hold editor layout or decoration, not behaviour. */
const UI_ONLY = /(^|\.)(_icon|_position)(\.|$)/;

export function FlowVersionDiffView({ diff, stepName }: Props) {
  const name = (id: string) => stepName?.(id) || id;
  if (diff.identical) {
    return <p className="text-sm text-muted-foreground" data-testid="flow-version-diff-identical">No differences.</p>;
  }
  return (
    <div className="grid gap-2 text-sm" data-testid="flow-version-diff">
      {diff.added.length > 0 && (
        <section data-testid="flow-version-diff-added">
          <h4 className="font-medium text-good">Added ({diff.added.length})</h4>
          <ul className="list-disc pl-5">{diff.added.map((s) => <li key={s.id}>{name(s.id)}{s.type ? ` (${s.type})` : ''}</li>)}</ul>
        </section>
      )}
      {diff.removed.length > 0 && (
        <section data-testid="flow-version-diff-removed">
          <h4 className="font-medium text-destructive">Removed ({diff.removed.length})</h4>
          <ul className="list-disc pl-5">{diff.removed.map((s) => <li key={s.id}>{name(s.id)}{s.type ? ` (${s.type})` : ''}</li>)}</ul>
        </section>
      )}
      {diff.changed.length > 0 && (
        <section data-testid="flow-version-diff-changed">
          <h4 className="font-medium text-warning">Changed ({diff.changed.length})</h4>
          <ul className="list-disc pl-5">
            {diff.changed.map((s) => (
              <li key={s.id}>{name(s.id)}: <span className="text-muted-foreground">{s.fields.filter((f) => !UI_ONLY.test(f)).join(', ') || 'layout only'}</span></li>
            ))}
          </ul>
        </section>
      )}
      {diff.meta_changed.length > 0 && (
        <section data-testid="flow-version-diff-meta">
          <h4 className="font-medium">Flow settings changed</h4>
          <p className="text-muted-foreground">{diff.meta_changed.join(', ')}</p>
        </section>
      )}
    </div>
  );
}
