import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { NativeSelect } from '@/components/ui/select';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { DecisionEmptyState } from '@/components/decision/DecisionEmptyState';
import type { EvalSetSummary } from '@/services/decision/decisionEvalApi';
import './evalMetricTypes';
import { formatPercent } from './evalFormat';
import { relativeTime } from '@/components/decision/policy/versionFormat';

interface EvalSetListProps {
  sets: EvalSetSummary[];
  canAuthor: boolean;
}

/** All eval sets, filterable by policy. */
export function EvalSetList({ sets, canAuthor }: EvalSetListProps) {
  const navigate = useNavigate();
  const [policy, setPolicy] = useState('all');
  const policies = useMemo(() => Array.from(new Set(sets.map((s) => s.policy))).sort(), [sets]);
  const visible = sets.filter((s) => policy === 'all' || s.policy === policy);

  if (sets.length === 0) {
    return (
      <DecisionEmptyState
        title="No evaluation sets yet"
        description="A set holds labelled cases. Run a policy over it to see how accurate, fast and costly each deployment is."
        action={canAuthor ? { label: 'New evaluation set', onClick: () => navigate('/decision-evals/new') } : undefined}
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {policies.length > 1 ? (
          <NativeSelect size="sm" aria-label="Filter by policy" value={policy} onChange={(e) => setPolicy(e.target.value)}>
            <option value="all">All policies</option>
            {policies.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </NativeSelect>
        ) : (
          <span />
        )}
        {canAuthor && (
          <Button size="sm" onClick={() => navigate('/decision-evals/new')}>
            New evaluation set
          </Button>
        )}
      </div>
      <div className="overflow-x-auto rounded border border-line">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Title</TableHead>
              <TableHead>Policy</TableHead>
              <TableHead className="text-right">Cases</TableHead>
              <TableHead>Last run</TableHead>
              <TableHead>Updated</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {visible.map((set) => (
              <TableRow
                key={set.name}
                className="cursor-pointer"
                data-testid={`set-row-${set.name}`}
                tabIndex={0}
                onClick={() => navigate(`/decision-evals/${set.name}`)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') navigate(`/decision-evals/${set.name}`);
                }}
              >
                <TableCell className="font-medium text-ink">{set.title}</TableCell>
                <TableCell>{set.policy}</TableCell>
                <TableCell className="text-right font-mono">{set.case_count}</TableCell>
                <TableCell>
                  {set.last_run ? (
                    <span className="inline-flex items-center gap-2">
                      <Badge variant="pill-success">{formatPercent(set.last_accuracy)}</Badge>
                      {set.last_n_cases != null && (
                        <span className="text-meta text-steel">
                          {set.last_n_correct != null ? `${set.last_n_correct} of ${set.last_n_cases}` : `${set.last_n_cases}`} cases
                        </span>
                      )}
                      <span className="font-mono text-meta text-steel">{set.last_run}</span>
                    </span>
                  ) : (
                    <span className="text-steel">Not run yet</span>
                  )}
                </TableCell>
                <TableCell className="text-steel"><time title={relativeTime(set.modified).title}>{relativeTime(set.modified).text}</time>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
