import { NavLink, useInRouterContext, useLocation } from 'react-router-dom';
import { usePermissions } from '@/contexts/PermissionsContext';
import { cn } from '@/lib/utils';
import { sectionForListPath, visibleTabs, type NavSection } from '@/lib/nav/sections';

/**
 * Link-based tabs for the sidebar's grouped sections (Agents, Workflows, Data, Activity). Renders itself only on a
 * section's list pages, never on detail or editor routes, and only for the tabs the person may open. Placed by
 * PageFrame / WorkSurfaceFrame directly under the page head.
 */
export function SectionTabs({ className }: { className?: string }) {
  // Frames are also rendered bare (no router) by isolated tests and previews; there is nothing to link then.
  return useInRouterContext() ? <SectionTabsRouted className={className} /> : null;
}

function SectionTabsRouted({ className }: { className?: string }) {
  const { pathname } = useLocation();
  const section = sectionForListPath(pathname);
  // Only list pages of a section read permissions, so pages elsewhere never need the provider.
  return section ? <SectionTabsRow section={section} className={className} /> : null;
}

function SectionTabsRow({ section, className }: { section: NavSection; className?: string }) {
  const { hasCapability, isLoading } = usePermissions();
  const tabs = visibleTabs(section, hasCapability, isLoading);
  if (tabs.length < 2) return null;

  return (
    <nav
      aria-label={`${section.title} sections`}
      data-testid="section-tabs"
      className={cn('flex shrink-0 gap-[22px] overflow-x-auto border-b border-line px-6 scrollbar-hidden', className)}
    >
      {tabs.map((tab) => (
        <NavLink
          key={tab.url}
          to={tab.url}
          end
          className={({ isActive }) =>
            cn(
              'inline-flex h-control-md items-center whitespace-nowrap border-b-[1.5px] pb-0.5 font-body text-[13px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              isActive ? '-mb-px border-ink font-[590] text-ink' : 'border-transparent text-steel hover:text-ink',
            )
          }
        >
          {tab.title}
        </NavLink>
      ))}
    </nav>
  );
}
