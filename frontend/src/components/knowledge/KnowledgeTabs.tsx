import { NavLink } from 'react-router-dom';
import { cn } from '@/lib/utils';

/** Sources | Needs attention. The count is the same number as the sidebar badge. */
export function KnowledgeTabs({ problems }: { problems: number }) {
  const tab = ({ isActive }: { isActive: boolean }) =>
    cn('flex items-center gap-1.5 border-b-2 pb-2 text-sm', isActive ? 'border-ink font-semibold text-ink' : 'border-transparent text-steel hover:text-ink');
  return (
    <nav className="mb-4 flex gap-5 border-b border-border" aria-label="Knowledge sections">
      <NavLink to="/knowledge" end className={tab}>
        Sources
      </NavLink>
      <NavLink to="/knowledge/needs-attention" className={tab}>
        Needs attention
        {problems > 0 && (
          <span className="rounded-full bg-destructive px-1.5 text-[10.5px] font-semibold leading-[16px] text-white" data-testid="problems-count">
            {problems}
          </span>
        )}
      </NavLink>
    </nav>
  );
}
