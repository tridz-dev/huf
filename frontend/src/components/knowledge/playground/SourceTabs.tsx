/** Tab row shared by the source page and its playground. Real routes, so the active tab survives reload. */
import { Link } from 'react-router-dom';
import { cn } from '@/lib/utils';

export function SourceTabs({ knowledgeSource, active }: { knowledgeSource: string; active: 'documents' | 'test' }) {
  const base = `/knowledge/${encodeURIComponent(knowledgeSource)}`;
  const tabs = [
    { key: 'documents', label: 'Documents', to: base },
    { key: 'test', label: 'Test', to: `${base}/test` },
  ] as const;
  return (
    <nav aria-label="Source sections" className="flex gap-5 border-b border-line">
      {tabs.map((t) => (
        <Link
          key={t.key}
          to={t.to}
          aria-current={active === t.key ? 'page' : undefined}
          className={cn(
            'border-b-2 pb-2.5 text-ui-text',
            active === t.key ? 'border-ink font-semibold text-ink' : 'border-transparent text-steel hover:text-ink',
          )}
        >
          {t.label}
        </Link>
      ))}
    </nav>
  );
}
