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
 * Sidebar items that host several routes as link tabs (SectionTabs). Only Agents and Flows do; every other sidebar
 * destination is a single page. The sidebar shows one item per section and links to its first accessible tab.
 */
export const NAV_SECTIONS: NavSection[] = [
  {
    id: 'agents',
    title: 'Agents',
    tabs: [
      { title: 'Agents', url: '/agents', capability: 'agent.use' },
      { title: 'Skills', url: '/skills', capability: 'agent.use' },
      { title: 'Prompts', url: '/prompts', capability: 'agent.use' },
    ],
    alsoActiveOn: ['/summary-prompts', '/console'],
  },
  {
    id: 'flows',
    title: 'Flows',
    tabs: [
      { title: 'Flows', url: '/flows', capability: PAGE_ACCESS.flows },
      { title: 'Procedures', url: '/procedures', capability: 'flows.use' },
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
