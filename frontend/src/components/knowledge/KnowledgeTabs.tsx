import { NavLink } from 'react-router-dom';
import { cn } from '@/lib/utils';
import { useProblemCount } from './problems/useProblems';

/** Overview | Sources | Needs attention. The count is the same number as the sidebar badge. */
export function KnowledgeTabs() {
  const problems = useProblemCount(true);
  const tab = ({ isActive }: { isActive: boolean }) =>
    cn('flex items-center gap-1.5 border-b-2 pb-2.5 text-ui-text', isActive ? 'border-ink font-semibold text-ink' : 'border-transparent text-steel hover:text-ink');
  return (
    <nav className="flex gap-5 border-b border-line" aria-label="Knowledge sections">
      <NavLink to="/knowledge/overview" className={tab}>
        Overview
      </NavLink>
      <NavLink to="/knowledge" end className={tab}>
        All documents
      </NavLink>
      <NavLink to="/knowledge/needs-attention" className={tab}>
        Needs attention
        {problems > 0 && (
          <span className="rounded-full bg-destructive px-1.5 text-meta font-semibold leading-[16px] text-destructive-foreground" data-testid="problems-count" title={`${problems} ${problems === 1 ? 'issue' : 'issues'}: failed or stalled documents, and sources that are not working`}>
            {problems} {problems === 1 ? 'issue' : 'issues'}
          </span>
        )}
      </NavLink>
    </nav>
  );
}
