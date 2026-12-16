import { ConnectionIndicator } from './common/ConnectionIndicator';
import * as React from "react"
import { ArrowLeft, Home, ChartColumnIncreasing, SquareAsterisk, FileText, Workflow, Database, Layers, MessageSquare, Clock, Activity, Cpu, Server, Users, BookOpen, Link2, Terminal, Settings, LayoutGrid, Brain, Sparkles, SquareChevronRight, ChevronsLeftRightEllipsis, GlobeLock, MessageCircle, Send, Keyboard, SlidersHorizontal, Boxes, Scale, type LucideIcon } from "lucide-react"
import { SOLUTIONS_WORD } from "@/components/solutions/labels"
import { useLocation } from "react-router-dom"

import { NavMain } from "@/components/nav-main"
import { NavUser } from "@/components/nav-user"
import { AppSidebarHeader } from "@/components/app-sidebar-header"
import { usePermissions } from "@/contexts/PermissionsContext"
import { PAGE_ACCESS } from "@/lib/permissions/pageAccess"
import { NAV_SECTIONS, visibleTabs } from "@/lib/nav/sections"
import { fetchDocCountQuiet } from "@/services/utilsApi"
import { doctype } from "@/data/doctypes"
import { useProblemCount } from "@/components/knowledge/problems/useProblems"
import { ShortcutKey } from "@/components/ui/shortcut-key"
import { useShortcutsHelp } from "@/components/shortcuts/ShortcutsHelpContext"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarHeader,
  SidebarRail,
} from "@/components/ui/sidebar"

/**
 * The arrays below list every individual destination. The sidebar itself shows one item per section
 * (see NAV_SECTIONS in lib/nav/sections.ts); the command palette still lists each destination here.
 *
 * Each nav item may declare an optional `capability` string or list.
 * If present the item is hidden from users who don't have that capability
 * (a list means any-of: one matching capability is enough).
 * Items with capability === null are always visible (e.g. Dashboard).
 */
export const dashboardNavItems = [
  {
    title: "Hub",
    url: "/",
    icon: Home,
    capability: PAGE_ACCESS.hub as unknown as string[],
  },
]

/**
 * Daily destinations, ordered by how often people reach for them.
 */
export const useNavItems = [
  {
    title: "Chat",
    url: "/chat",
    icon: MessageSquare,
    capability: "chat.use",
  },
  {
    title: "Agents",
    url: "/agents",
    icon: SquareAsterisk,
    capability: "agent.use",
  },
  {
    title: "Apps",
    url: "/apps",
    icon: LayoutGrid,
    capability: "agent.use",
  },
]

export const buildNavItems = [
  {
    title: "Flows",
    url: "/flows",
    icon: Workflow,
    capability: "flows.use",
  },
  {
    title: "Procedures",
    url: "/procedures",
    icon: Layers,
    capability: "flows.use",
  },
  {
    title: "Automations",
    url: "/automations",
    icon: Clock,
    capability: "agent.use",
  },
  {
    title: "Decisions",
    url: "/decisions",
    icon: SquareChevronRight,
    capability: "decision.author",
  },
]

/**
 * Library: the knowledge and data agents draw on.
 */
export const libraryNavItems = [
  {
    title: "Knowledge",
    url: "/knowledge",
    icon: BookOpen,
    capability: "agent.use",
  },
  {
    title: "Skills",
    url: "/skills",
    icon: Sparkles,
    capability: "agent.use",
  },
  {
    title: "Prompts",
    url: "/prompts",
    icon: FileText,
    capability: "agent.use",
  },
  {
    title: "Tables",
    url: "/data",
    icon: Database,
    capability: [
      "data.tables.manage",
      "data.records.view_own",
      "data.records.view_all",
    ],
  },
  {
    title: "Memory",
    url: "/memory",
    icon: Brain,
    capability: "agent.use",
  },
]

export const operateNavItems = [
  {
    title: "Executions",
    url: "/executions",
    icon: Activity,
    capability: "agent.use",
  },
  {
    title: "Dashboard",
    url: "/dashboard",
    icon: ChartColumnIncreasing,
    capability: PAGE_ACCESS.dashboard,
  },
]

/**
 * Destinations that are not in the sidebar but stay reachable from the
 * command palette and from in-page entry points (Playground: Agents page).
 */
export const paletteOnlyNavItems = [
  {
    title: "Playground",
    url: "/playground",
    icon: Terminal,
    capability: "agent.use",
  },
]

/**
 * Settings is a second-level rail, not an accordion. Opening it replaces the
 * primary navigation so the longer administration list never pushes the main
 * destinations off-screen.
 */
export const settingsNavGroups: Array<{ label?: string; items: Array<{ title: string; url: string; icon: LucideIcon; capability: string | string[] | null }> }> = [
  {
    items: [
      { title: "General", url: "/settings/general", icon: SlidersHorizontal, capability: null },
      { title: "AI providers & models", url: "/providers", icon: Cpu, capability: ["system.providers.manage", "decision.admin"] },
      { title: "Price checks", url: "/settings/price-checks", icon: Scale, capability: "system.settings.manage" },
      { title: "MCP servers", url: "/mcp", icon: Server, capability: "system.mcp.manage" },
      { title: "Gateways", url: "/gateways", icon: GlobeLock, capability: "system.integrations.manage" },
      { title: "Channels", url: "/channels", icon: MessageCircle, capability: "system.integrations.manage" },
      { title: "Telegram", url: "/telegram", icon: Send, capability: "system.integrations.manage" },
      { title: "Integrations", url: "/integrations", icon: Link2, capability: "system.integrations.manage" },
      { title: SOLUTIONS_WORD, url: "/solutions", icon: Boxes, capability: "system.integrations.manage" },
      { title: "Code execution", url: "/execution-profiles", icon: SquareChevronRight, capability: "agent.use" },
      { title: "SSH connections", url: "/ssh-connections", icon: ChevronsLeftRightEllipsis, capability: "agent.use" },
      { title: "Subscription runtimes", url: "/subscription-runtimes", icon: Cpu, capability: "agent.use" },
      {
        title: "Members",
        url: "/members",
        icon: Users,
        capability: ["users.manage", "roles.manage"],
      },
      { title: "DeskAI", url: "/settings/deskai", icon: Sparkles, capability: "roles.manage" },
      { title: "Extensions", url: "/settings/extensions", icon: Terminal, capability: "roles.manage" },
      { title: "Developer", url: "/settings/developer", icon: Terminal, capability: null },
    ],
  },
]

/**
 * Filters nav items by capability against the current user's granted set.
 * While permissions are loading, only uncapability-gated items are shown so
 * the sidebar (or any other nav consumer, e.g. the command palette) doesn't
 * flash/jump once capabilities resolve.
 */
export function filterItemsByCapability<T extends { capability: string | string[] | null }>(
	items: T[],
	hasCapability: (capability: string) => boolean,
	isLoading: boolean,
) {
	if (isLoading) {
		return items.filter((item) => item.capability === null)
	}
	return items.filter((item) => {
		if (item.capability === null) return true
		const caps = Array.isArray(item.capability) ? item.capability : [item.capability]
		return caps.some((cap) => hasCapability(cap))
	})
}

const SECTION_META: Record<string, { icon: LucideIcon }> = {
  agents: { icon: SquareAsterisk },
  workflows: { icon: Workflow },
  data: { icon: Database },
  activity: { icon: Activity },
}

export function AppSidebar({ ...props }: React.ComponentProps<typeof Sidebar>) {
  const location = useLocation()
  const { hasCapability, isLoading } = usePermissions()
  const [agentCount, setAgentCount] = React.useState<number | undefined>(undefined)
  const { setOpen: setShortcutsHelpOpen } = useShortcutsHelp()

  // Only people whose role reads agents ask for the count; everyone else would get a refusal in the background.
  const canSeeAgents = !isLoading && hasCapability("agent.use")
  React.useEffect(() => {
    if (!canSeeAgents) return
    let cancelled = false
    fetchDocCountQuiet(doctype.Agent).then((count) => {
      if (!cancelled) {
        setAgentCount(count)
      }
    })
    return () => {
      cancelled = true
    }
  }, [canSeeAgents])

	const isPathInItems = (items: { url: string }[]) =>
		items.some(
			(item) =>
				location.pathname === item.url || location.pathname.startsWith(item.url + "/"),
		)

	// While permissions are loading show only uncapability-gated items so the
	// sidebar doesn't flash/jump once capabilities resolve.
	const dashboardItems = filterItemsByCapability(dashboardNavItems, hasCapability, isLoading)
	const chatAppsItems = filterItemsByCapability(useNavItems, hasCapability, isLoading).filter(
		(item) => item.url !== "/agents",
	)
	const knowledgeProblems = useProblemCount(hasCapability("agent.use"))
	const sectionItems = NAV_SECTIONS.flatMap((section) => {
		const tabs = visibleTabs(section, hasCapability, isLoading)
		if (tabs.length === 0) return []
		const meta = SECTION_META[section.id]
		return [{
			title: section.title,
			url: tabs[0].url,
			icon: meta.icon,
			matchPaths: [...tabs, ...section.tabs].map((t) => t.url).concat(section.alsoActiveOn ?? []),
			count: section.id === "agents" ? agentCount : undefined,
			alert: section.id === "data" ? knowledgeProblems : undefined,
		}]
	})
	// Hub, Chat and Apps first (daily destinations), then the grouped sections.
	const mainItems = [
		...dashboardItems,
		...chatAppsItems.filter((i) => i.url === "/chat"),
		...chatAppsItems.filter((i) => i.url === "/apps"),
		...sectionItems,
	]
  const settingsGroups = settingsNavGroups
    .map((group) => ({
      ...group,
      items: filterItemsByCapability(
        group.items as Array<(typeof group.items)[number] & { capability: string | string[] | null }>,
        hasCapability,
        isLoading,
      ),
    }))
    .filter((group) => group.items.length > 0)
  const settingsItems = settingsGroups.flatMap((group) => group.items)
  const settingsActive = isPathInItems(settingsItems)
  const [settingsMode, setSettingsMode] = React.useState(settingsActive)

  React.useEffect(() => {
    if (settingsActive) {
      setSettingsMode(true)
    }
  }, [settingsActive])

  return (
    <Sidebar collapsible="icon" {...props}>
      <SidebarHeader>
        <AppSidebarHeader />
      </SidebarHeader>
      <SidebarContent>
        {settingsMode ? (
          <>
            <SidebarMenu className="px-2">
              <SidebarMenuItem>
                <SidebarMenuButton
                  tooltip="Back to main navigation"
                  onClick={() => setSettingsMode(false)}
                  className="font-medium"
                >
                  <ArrowLeft strokeWidth={1.6} />
                  <span className="font-body text-ui-text group-data-[collapsible=icon]:hidden">
                    Settings
                  </span>
                </SidebarMenuButton>
              </SidebarMenuItem>
            </SidebarMenu>
            {settingsGroups.map((group) => (
              <NavMain key={group.label ?? "settings"} items={group.items} label={group.label} />
            ))}
          </>
        ) : (
          <>
            {mainItems.length > 0 && <NavMain items={mainItems} />}
          </>
        )}
      </SidebarContent>
      <SidebarFooter className="p-0 mb-1 mt-2 border-t border-sidebar-border">
        {!settingsMode && settingsItems.length > 0 && (
          <SidebarMenu className="px-2 pt-2">
            <SidebarMenuItem>
              <SidebarMenuButton tooltip="Settings" onClick={() => setSettingsMode(true)}>
                <Settings strokeWidth={1.6} />
                <span className="font-body text-ui-text group-data-[collapsible=icon]:hidden">Settings</span>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        )}
        {!settingsMode && (
          <SidebarMenu className="px-2">
            <SidebarMenuItem>
              <SidebarMenuButton
                tooltip="Keyboard shortcuts"
                onClick={() => setShortcutsHelpOpen(true)}
                className="group/shortcut-hint group-data-[collapsible=icon]:justify-center"
              >
                <Keyboard strokeWidth={1.6} />
                <span className="font-body text-ui-text flex-1 group-data-[collapsible=icon]:hidden">
                  Keyboard shortcuts
                </span>
                <ShortcutKey
                  size="sm"
                  hoverOnly="shortcut-hint"
                  className="group-data-[collapsible=icon]:hidden"
                >
                  ?
                </ShortcutKey>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        )}
        <div className="px-4 py-1 flex justify-end group-data-[collapsible=icon]:justify-center">
          <ConnectionIndicator />
        </div>
        <NavUser />
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}
