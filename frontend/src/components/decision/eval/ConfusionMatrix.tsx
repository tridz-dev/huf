import { cn } from '@/lib/utils';
import { ABSTAIN_LABEL, NONE_LABEL, displayLabel } from './evalFormat';

const HIT_TINT = ['', 'bg-signal/10', 'bg-signal/20', 'bg-signal/30', 'bg-signal/40', 'bg-signal/50'];
const MISS_TINT = ['', 'bg-destructive/10', 'bg-destructive/20', 'bg-destructive/30', 'bg-destructive/40', 'bg-destructive/50'];

interface ConfusionMatrixProps {
  matrix: Record<string, Record<string, number>>;
}

function bucket(count: number, max: number): number {
  if (!count || !max) return 0;
  return Math.max(1, Math.min(5, Math.ceil((count / max) * 5)));
}

/** Expected labels down the side, answered labels across the top. */
export function ConfusionMatrix({ matrix }: ConfusionMatrixProps) {
  const rows = Object.keys(matrix).sort();
  // Real labels first, then the undecided column, then "No answer".
  const rank = (label: string) => (label === NONE_LABEL ? 2 : label === ABSTAIN_LABEL ? 1 : 0);
  const columns = Array.from(new Set([...rows.filter((r) => r !== ABSTAIN_LABEL), ...rows.flatMap((r) => Object.keys(matrix[r]))])).sort(
    (a, b) => rank(a) - rank(b) || a.localeCompare(b)
  );
  const max = Math.max(0, ...rows.flatMap((r) => Object.values(matrix[r])));
  if (rows.length === 0) return <p className="text-ui-text text-steel">No labelled answers yet.</p>;
  return (
    <div className="overflow-x-auto rounded border border-line">
      <table className="w-full border-collapse text-ui-text" aria-label="Confusion matrix">
        <thead>
          <tr>
            <th scope="col" className="p-2 text-left text-meta font-medium text-steel">
              Expected \ Answered
            </th>
            {columns.map((col) => (
              <th key={col} scope="col" className="p-2 text-right text-meta font-medium text-steel">
                {displayLabel(col)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row} className="border-t border-line">
              <th scope="row" className="p-2 text-left font-medium text-ink">
                {displayLabel(row)}
              </th>
              {columns.map((col) => {
                const count = matrix[row][col] ?? 0;
                const tint = (row === col ? HIT_TINT : MISS_TINT)[bucket(count, max)];
                return (
                  <td
                    key={col}
                    data-testid={`cm-${row}-${col}`}
                    className={cn('p-2 text-right font-mono', tint, count === 0 && 'text-steel-soft')}
                  >
                    {count}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
