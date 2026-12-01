/** Overview | Sources tab row for the knowledge area (real routes). */
import { Link } from 'react-router-dom';
import { cn } from '@/lib/utils';

export function KnowledgeTabs({ active }: { active: 'overview' | 'sources' }) {
  const tabs = [
    { key: 'overview', label: 'Overview', to: '/knowledge/overview' },
    { key: 'sources', label: 'Sources', to: '/knowledge' },
  ] as const;
  return (
    <nav aria-label="Knowledge sections" className="flex gap-5 border-b border-line">
      {tabs.map((t) => (
        <Link
          key={t.key}
          to={t.to}
          aria-current={active === t.key ? 'page' : undefined}
          className={cn('border-b-2 pb-2.5 text-ui-text', active === t.key ? 'border-ink font-semibold text-ink' : 'border-transparent text-steel hover:text-ink')}
        >
          {t.label}
        </Link>
      ))}
    </nav>
  );
}
