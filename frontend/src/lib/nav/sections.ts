import { PAGE_ACCESS } from '@/lib/permissions/pageAccess';

/** A capability name, any-of list, or null for "always visible". */
export type NavCapability = string | readonly string[] | null;

export interface SectionTab {
  title: string;
  /** The list route this tab shows. Detail routes under it keep the section highlighted in the sidebar. */
  url: string;
  capability: NavCapability;
}

export interface NavSection {
  id: string;
  title: string;
  tabs: SectionTab[];
  /** Extra route prefixes that belong to the section (aliases and sibling list routes) without being tabs. */
  alsoActiveOn?: string[];
}

/**
 * The sidebar's grouped destinations. Each tab is an existing route; the sidebar shows one item per section and the
 * section tabs row (SectionTabs) switches between its tabs. Single-page destinations (Hub, Chat, Apps) are not listed.
 */
export const NAV_SECTIONS: NavSection[] = [
  {
    id: 'agents',
    title: 'Agents',
    tabs: [
      { title: 'Agents', url: '/agents', capability: 'agent.use' },
      { title: 'Skills', url: '/skills', capability: 'agent.use' },
      { title: 'Prompts', url: '/prompts', capability: 'agent.use' },
      { title: 'Memory', url: '/memory', capability: 'agent.use' },
      { title: 'Playground', url: '/playground', capability: 'agent.use' },
    ],
    alsoActiveOn: ['/summary-prompts', '/console'],
  },
  {
    id: 'workflows',
    title: 'Workflows',
    tabs: [
      { title: 'Flows', url: '/flows', capability: PAGE_ACCESS.flows },
      { title: 'Procedures', url: '/procedures', capability: 'flows.use' },
      { title: 'Automations', url: '/automations', capability: 'agent.use' },
      { title: 'Decisions', url: '/decisions', capability: 'decision.author' },
    ],
    alsoActiveOn: ['/decision-policies', '/decision-evals'],
  },
  {
    id: 'data',
    title: 'Data',
    tabs: [
      { title: 'Knowledge', url: '/knowledge', capability: 'agent.use' },
      {
        title: 'Tables',
        url: '/data',
        capability: ['data.tables.manage', 'data.records.view_own', 'data.records.view_all'],
      },
    ],
  },
  {
    id: 'activity',
    title: 'Activity',
    tabs: [
      { title: 'Executions', url: '/executions', capability: PAGE_ACCESS.executions },
      { title: 'Dashboard', url: '/dashboard', capability: PAGE_ACCESS.dashboard },
    ],
  },
];

export function pathInRoute(pathname: string, url: string): boolean {
  return pathname === url || pathname.startsWith(url + '/');
}

/** True when the current path is any of the section's tab routes (including sub-paths) or one of its aliases. */
export function sectionMatchesPath(section: NavSection, pathname: string): boolean {
  return [...section.tabs.map((t) => t.url), ...(section.alsoActiveOn ?? [])].some((u) => pathInRoute(pathname, u));
}

/** The section whose tab list page is exactly `pathname` (trailing slash ignored), or undefined on detail pages. */
export function sectionForListPath(pathname: string): NavSection | undefined {
  const path = pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname;
  return NAV_SECTIONS.find((s) => s.tabs.some((t) => t.url === path));
}

export function canSee(
  capability: NavCapability,
  hasCapability: (capability: string) => boolean,
  isLoading: boolean,
): boolean {
  if (capability === null) return true;
  if (isLoading) return false;
  const caps = typeof capability === 'string' ? [capability] : capability;
  return caps.some((cap) => hasCapability(cap));
}

export function visibleTabs(
  section: NavSection,
  hasCapability: (capability: string) => boolean,
  isLoading: boolean,
): SectionTab[] {
  return section.tabs.filter((t) => canSee(t.capability, hasCapability, isLoading));
}
