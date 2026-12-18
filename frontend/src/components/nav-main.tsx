import { FlaskConical, type LucideIcon } from "lucide-react"
import { NavLink, useLocation } from "react-router-dom"

import { Badge } from "@/components/ui/badge"
import {
  SidebarGroup,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar"

export function NavMain({
  items,
  label,
}: {
  items: {
    title: string
    url: string
    icon?: LucideIcon
    count?: number
    badge?: string
    /** Info pill shown next to the title (e.g. "Wallet"). */
    tag?: string
    /** Extra path prefixes that also mark this item active. */
    matchPrefixes?: string[]
    /** Red count pill for things that need action (distinct from the muted `count`). */
    alert?: number
  }[]
  label?: string
}) {
  const location = useLocation()
  const { isMobile, setOpenMobile } = useSidebar()

  const handleNavClick = () => {
    if (isMobile) {
      setOpenMobile(false)
    }
  }

  return (
    <SidebarGroup>
      {label && <SidebarGroupLabel>{label}</SidebarGroupLabel>}
      <SidebarMenu>
        {items.map((item) => {
          const isActive = location.pathname === item.url ||
            (item.url !== '/' && location.pathname.startsWith(item.url)) ||
            !!item.matchPrefixes?.some(
              (p) => location.pathname === p || location.pathname.startsWith(p + '/'),
            )

          return (
            <SidebarMenuItem key={item.title}>
              <SidebarMenuButton asChild tooltip={item.title} isActive={isActive}>
                {/*
                  No `w-full` here: SidebarMenuButton's own base class already
                  sets it, and repeating it via Slot's plain className
                  concatenation puts a second width declaration after the
                  collapsed-rail's fixed 38px width, which is exactly the kind
                  of callsite-beats-component override that keeps the rail from
                  sizing correctly.
                */}
                <NavLink to={item.url} onClick={handleNavClick} className="flex items-center gap-2">
                  {item.icon && <item.icon strokeWidth={1.6} />}
                  <span className="font-body text-[13.5px] group-data-[collapsible=icon]:hidden">
                    {item.title}
                  </span>
                  {(item.badge || item.tag || typeof item.count === 'number' || !!item.alert) && (
                    <div className="ml-auto flex items-center gap-1.5 group-data-[collapsible=icon]:hidden">
                      {item.tag && (
                        <Badge variant="pill-info" size="sm">{item.tag}</Badge>
                      )}
                      {item.badge && (
                        <span
                          title={item.badge}
                          aria-label={item.badge}
                          role="img"
                          className="flex items-center text-steel-soft opacity-70 hover:opacity-100 transition-opacity"
                        >
                          <FlaskConical className="!size-[12.5px]" strokeWidth={1.5} />
                        </span>
                      )}
                      {!!item.alert && (
                        <span
                          className="min-w-5 rounded-full bg-destructive px-1.5 text-center text-meta font-semibold leading-[18px] text-white"
                          aria-label={`${item.alert} ${item.alert === 1 ? 'document needs' : 'documents need'} attention`}
                          title={`${item.alert} ${item.alert === 1 ? 'document needs' : 'documents need'} attention`}
                          data-testid="nav-alert"
                        >
                          {item.alert}
                        </span>
                      )}
                      {typeof item.count === 'number' && (
                        <span className="font-mono text-[10.5px] text-steel">
                          {item.count}
                        </span>
                      )}
                    </div>
                  )}
                </NavLink>
              </SidebarMenuButton>
            </SidebarMenuItem>
          )
        })}
      </SidebarMenu>
    </SidebarGroup>
  )
}
