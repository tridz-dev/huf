import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { friendlyModelName } from '@/lib/display/modelName';
import { toast } from "sonner";
import {
    ArrowLeft,
    BarChart3,
    Check,
    ChevronDown,
    MoreVertical,
    Archive,
    Trash2,
    Undo2,
    PanelLeft,
    PanelLeftOpen,
    Pencil,
    Plus,
    Search,
    Settings,
    Zap,
} from "lucide-react";
import { Button } from "../ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "../ui/popover";
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuTrigger,
} from "../ui/dropdown-menu";
import { cn } from "@/lib/utils";
import { getInitials } from "@/utils/getInitials";
import { lifecycleActionsFor } from "./conversationActions";
import { changeConversationStatus } from "./shell/changeStatus";
import { CONVERSATION_STATUS_EVENT } from "./shell/useConversationGate";
import { getConversation, hostFromConversation, type DesktopHostRef } from "@/services/chatApi";
import { getAgent, getChatAgents, type ChatAgentItem } from "@/services/agentApi";
import type { AgentDoc } from "@/types/agent.types";
import { DEFAULT_AGENT_COLOR } from "@/data/color";
import { ConversationDataPanel } from "@/components/conversation/ConversationDataPanel";
import { getProject } from "@/services/projectApi";
import { resolveDefaultChatAgent } from "./shell/defaultAgent";
import { draftAutomationFromConversation } from "@/services/automationApi";
import { DesktopHostBadge } from "./desktop/DesktopHostBadge";
import { DesktopPermissionModeControl } from "./desktop/DesktopPermissionModeControl";
import { linkRoutes } from '@/lib/link-routes';

interface ChatWindowHeaderProps {
    chatId?: string | null;
    onToggleSidebar?: () => void;
    /** Whether the right-docked artifact preview pane is currently open. Drives
     * the toggle glyph's fill state (spec section 28). */
    artifactPaneOpen?: boolean;
    /** Toggles the artifact preview pane. The toggle button only renders when
     * this is provided, so the control is never present-but-inert. */
    onToggleArtifactPane?: () => void;
    /** Whether the right-docked conversation analytics pane is currently open.
     * Sibling of artifactPaneOpen - drives the analytics toggle's fill state. */
    analyticsPaneOpen?: boolean;
    /** Toggles the analytics pane. Sibling of onToggleArtifactPane: the
     * toggle button only renders when this is provided. */
    onToggleAnalyticsPane?: () => void;
    /** Whether the left rail is collapsed. When true, the header gains a
     * leading icon cluster (expand rail, Dashboard, New, divider) in place
     * of the plain sidebar-open button (spec 28.5). */
    railCollapsed?: boolean;
    /** Expands the collapsed rail. Only meaningful when `railCollapsed` is
     * true; supplied by the component that owns the rail's collapse state. */
    onExpandRail?: () => void;
}

export function ChatWindowHeader({
    chatId: chatIdProp,
    onToggleSidebar,
    artifactPaneOpen,
    onToggleArtifactPane,
    analyticsPaneOpen,
    onToggleAnalyticsPane,
    railCollapsed,
    onExpandRail,
}: ChatWindowHeaderProps) {
    const { chatId: routeChatId } = useParams<{ chatId?: string }>();
    const [searchParams] = useSearchParams();
    const navigate = useNavigate();
    const chatId = chatIdProp ?? (routeChatId && routeChatId !== 'new' ? routeChatId : null);

    const [agent, setAgent] = useState<AgentDoc | null>(null);
    const [conversationModel, setConversationModel] = useState<string | null>(null);
    const [conversationTitle, setConversationTitle] = useState<string | null>(null);
    // Spec §9/§22: switching agents starts a new conversation rather than
    // mutating this one - when the open conversation belongs to a Project,
    // that new conversation must inherit it. Tracked separately from the
    // model/title state above so `AgentSwitcher` can read it regardless of
    // whether `agent` has resolved yet.
    const [conversationProject, setConversationProject] = useState<string | null>(null);
    // Where the open conversation runs when Huf Desktop hosts it; null for server conversations.
    const [conversationStatus, setConversationStatusState] = useState<string>('Active');
    const [conversationHost, setConversationHost] = useState<DesktopHostRef | null>(null);
    // Bumped when a rebind moves the conversation to another workspace, so the label re-reads.
    const [hostRefreshKey, setHostRefreshKey] = useState(0);
    const [switcherOpen, setSwitcherOpen] = useState(false);
    const [dataPanelOpen, setDataPanelOpen] = useState(false);
    const [creatingAutomation, setCreatingAutomation] = useState(false);

    async function handleCreateAutomationFromChat() {
        if (!chatId || creatingAutomation) return;
        setCreatingAutomation(true);
        try {
            const draft = await draftAutomationFromConversation(chatId);
            if (!draft?.agent) {
                toast.error("Couldn't create an automation from this chat", {
                    description: "This conversation isn't linked to an agent.",
                });
                return;
            }
            // AutomationFormPage already reads `?agent=` to pre-select the
            // Agent on the create form; the rest (instruction, description)
            // is left for the user to fill in from what they just discussed
            // -- see huf.ai.automation.api.draft_automation_from_conversation.
            navigate(`/automations/new?agent=${encodeURIComponent(draft.agent)}`);
        } catch (error) {
            // draftAutomationFromConversation re-throws via handleFrappeError
            // (it never shows a toast itself) -- without this catch, any
            // failure here (a permission edge case, a network blip) was
            // completely silent: the menu just closed with no feedback at
            // all, only a console.error nobody but a developer would see.
            console.error('Error creating automation from chat:', error);
            toast.error("Couldn't create an automation from this chat", {
                description: "Please try again.",
            });
        } finally {
            setCreatingAutomation(false);
        }
    }

    useEffect(() => {
        const onHostChanged = (event: Event) => {
            const detail = (event as CustomEvent<{ conversationId?: string }>).detail;
            if (!detail?.conversationId || detail.conversationId === chatId) {
                setHostRefreshKey((n) => n + 1);
            }
        };
        window.addEventListener('huf:conversation-host-changed', onHostChanged);
        return () => window.removeEventListener('huf:conversation-host-changed', onHostChanged);
    }, [chatId]);

    useEffect(() => {
        let cancelled = false;

        if (!chatId) {
            setConversationModel(null);
            setConversationTitle(null);
            setConversationProject(null);
            setConversationHost(null);
        }

        async function fetchAgentData() {
            try {
                let agentName: string | null = null;
                let model: string | null = null;
                let title: string | null = null;

                if (chatId) {
                    try {
                        const conversation = await getConversation(chatId);
                        if (conversation?.agent) {
                            agentName = conversation.agent;
                        }
                        if (conversation?.model) {
                            model = conversation.model;
                        }
                        if (conversation?.title) {
                            title = conversation.title;
                        }
                        if (!cancelled) {
                            setConversationModel(model);
                            setConversationTitle(title);
                            setConversationProject(conversation?.project ?? null);
                            setConversationStatusState((conversation as { status?: string } | undefined)?.status ?? 'Active');
                            setConversationHost(conversation ? (hostFromConversation(conversation) ?? null) : null);
                        }
                    } catch (error) {
                        console.error('Error fetching conversation:', error);
                        if (!cancelled) {
                            toast.error("Failed to load conversation", {
                                description: "Could not fetch conversation details. Please try again.",
                                duration: 5000,
                            });
                        }
                        return;
                    }
                } else {
                    agentName = searchParams.get('agent') || (await resolveDefaultChatAgent(getChatAgents));
                }

                if (agentName) {
                    try {
                        const agentData = await getAgent(agentName);
                        if (!cancelled) {
                            setAgent(agentData);
                        }
                    } catch (error) {
                        console.error('Error fetching agent:', error);
                        if (!cancelled) {
                            toast.error("Failed to load agent", {
                                description: "Could not fetch agent details. Please try again.",
                                duration: 5000,
                            });
                            setAgent(null);
                        }
                    }
                } else {
                    if (!cancelled) {
                        setAgent(null);
                    }
                }
            } catch (error) {
                console.error('Error fetching agent data:', error);
                if (!cancelled) {
                    toast.error("Failed to load agent data", {
                        description: "An unexpected error occurred. Please try again.",
                        duration: 5000,
                    });
                    setAgent(null);
                }
            }
        }

        fetchAgentData();

        return () => {
            cancelled = true;
        };
    }, [chatId, searchParams, hostRefreshKey]);

    useEffect(() => {
        const onStatus = (event: Event) => {
            const detail = (event as CustomEvent<{ conversationId: string; status: string }>).detail;
            if (detail?.conversationId === chatId) setConversationStatusState(detail.status);
        };
        window.addEventListener(CONVERSATION_STATUS_EVENT, onStatus);
        return () => window.removeEventListener(CONVERSATION_STATUS_EVENT, onStatus);
    }, [chatId]);

    // Project crumb (U-06): resolve the conversation's project to its display name.
    const [projectName, setProjectName] = useState<string | null>(null);
    useEffect(() => {
        if (!conversationProject) {
            setProjectName(null);
            return;
        }
        let cancelled = false;
        getProject(conversationProject).then((project) => {
            if (!cancelled) setProjectName(project?.project_name ?? null);
        });
        return () => {
            cancelled = true;
        };
    }, [conversationProject]);

    // Rename (rail row, overflow menu) and auto-naming dispatch this event;
    // without a listener the header kept showing the stale title (B-12).
    useEffect(() => {
        const onTitleUpdated = (event: Event) => {
            const detail = (event as CustomEvent<{ conversationId: string; title: string }>).detail;
            if (detail && detail.conversationId === chatId) {
                setConversationTitle(detail.title);
            }
        };
        window.addEventListener('huf:conversation-title-updated', onTitleUpdated);
        return () => window.removeEventListener('huf:conversation-title-updated', onTitleUpdated);
    }, [chatId]);

    const showOpenSidebarBtn = !!onToggleSidebar;

    // Double-clicking the title renames the conversation (same event as the overflow menu).
    const requestRename = () => {
        if (!chatId || !conversationTitle) return;
        window.dispatchEvent(
            new CustomEvent('huf:conversation-rename-request', { detail: { conversationId: chatId } })
        );
    };

    const model = conversationModel || agent?.model;
    // For an existing conversation, use its own project. For a not-yet-
    // created chat, fall back to `?project=` so a Project's "+ New chat"
    // entry point (which lands here with that param already set) still
    // carries the project through an agent switch before any message
    // has been sent.
    const projectForSwitch = chatId ? conversationProject : searchParams.get('project');
    const showConversationData = !!chatId && agent?.enable_conversation_data === 1;

    // Spec 28.1 uses `padding: 0 16px`; the collapsed-rail row (28.5) is
    // `0 14px`. The extra icon cluster only appears when collapsed, so the
    // tighter padding is scoped to that state alone.
    const headerClassName = cn(
        "flex h-chat-header flex-none items-center gap-2.5 border-b border-paper-deep bg-panel",
        railCollapsed ? "px-[14px]" : "px-4",
    );

    if (!agent) {
        return (
            <header className={headerClassName}>
                <h1 className="sr-only">New chat</h1>
                {railCollapsed ? (
                    <CollapsedRailCluster onExpandRail={onExpandRail} navigate={navigate} />
                ) : (
                    showOpenSidebarBtn && (
                        <Button
                            type="button"
                            variant="ghost"
                            size="icon"
                            className="h-8 w-8 text-steel hover:text-ink"
                            onClick={onToggleSidebar}
                            data-rail-opener=""
                        >
                            <PanelLeftOpen className="w-4 h-4" />
                            <span className="sr-only">Open conversations</span>
                        </Button>
                    )
                )}
                <AgentSwitcher currentAgentName={null} projectId={projectForSwitch} open={switcherOpen} onOpenChange={setSwitcherOpen}>
                    <button
                        type="button"
                        className="flex items-center gap-1 rounded-md -mx-1 px-1 text-sm font-semibold text-ink hover:bg-paper-deep"
                    >
                        <span className="truncate max-w-[200px]">No agent selected</span>
                        <ChevronDown className="w-3.5 h-3.5 shrink-0 text-steel-soft" />
                    </button>
                </AgentSwitcher>
                <span className="flex-1" />
                <AnalyticsPaneToggle open={analyticsPaneOpen} onToggle={onToggleAnalyticsPane} />
                <ArtifactPaneToggle open={artifactPaneOpen} onToggle={onToggleArtifactPane} />
            </header>
        );
    }

    // Spec 28.2: with the artifact pane (or the sibling analytics pane) open,
    // the header simplifies down to the title, a flex spacer, and the pane
    // toggles — the picker chevron, model text, and overflow dots all drop out.
    if (artifactPaneOpen || analyticsPaneOpen) {
        return (
            <header className={headerClassName}>
                <h1 className="sr-only">{conversationTitle || agent.agent_name}</h1>
                <span
                    className="truncate text-sm font-[590] tracking-[-0.01em] text-ink"
                    onDoubleClick={requestRename}
                >
                    {conversationTitle || agent.agent_name}
                </span>
                {conversationTitle && <span className="hidden shrink-0 text-micro text-steel-soft sm:inline">{agent.agent_name}</span>}
                {conversationProject && projectName && (
                <Link
                    to={`/chat/projects/${encodeURIComponent(conversationProject)}`}
                    title={`Project: ${projectName}`}
                    className="hidden max-w-[140px] shrink truncate text-micro text-steel-soft hover:text-ink sm:inline"
                >
                    {projectName}
                </Link>
                )}
                {conversationHost && <DesktopHostBadge host={conversationHost} compact />}
                <span className="flex-1" />
                <AnalyticsPaneToggle open={analyticsPaneOpen} onToggle={onToggleAnalyticsPane} />
                <ArtifactPaneToggle open={artifactPaneOpen} onToggle={onToggleArtifactPane} />
            </header>
        );
    }

    return (
        <header className={headerClassName}>
            <h1 className="sr-only">{conversationTitle || agent.agent_name}</h1>
            {railCollapsed ? (
                <CollapsedRailCluster onExpandRail={onExpandRail} navigate={navigate} />
            ) : (
                showOpenSidebarBtn && (
                    <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 text-steel hover:text-ink"
                        onClick={onToggleSidebar}
                        data-rail-opener=""
                    >
                        <PanelLeftOpen className="w-4 h-4" />
                        <span className="sr-only">Open conversations</span>
                    </Button>
                )
            )}

            {/* Spec 28.4: the title chevron opens the picker itself, not a two-item
                menu. Switching stays in the conversation; settings navigates away —
                those two different outcomes never share a menu (see the overflow
                menu below for the navigate-away actions). */}
            <AgentSwitcher currentAgentName={agent.name} projectId={projectForSwitch} open={switcherOpen} onOpenChange={setSwitcherOpen}>
                <button
                    type="button"
                    className="-mx-1 flex min-w-0 items-center gap-1 rounded-md px-1 py-0.5 hover:bg-paper-deep"
                >
                    <span
                        className="truncate text-sm font-[590] tracking-[-0.01em] text-ink"
                        onDoubleClick={requestRename}
                    >
                        {conversationTitle || agent.agent_name}
                    </span>
                    {conversationTitle && <span className="shrink-0 text-micro text-steel-soft">{agent.agent_name}</span>}
                    <ChevronDown className="size-[14px] shrink-0 text-steel-soft" />
                </button>
            </AgentSwitcher>

            {conversationProject && projectName && (
                <Link
                    to={`/chat/projects/${encodeURIComponent(conversationProject)}`}
                    title={`Project: ${projectName}`}
                    className="hidden max-w-[140px] shrink truncate text-micro text-steel-soft hover:text-ink sm:inline"
                >
                    {projectName}
                </Link>
            )}

            {model && <span className="hidden whitespace-nowrap text-meta text-steel-soft sm:inline" title={model}>{friendlyModelName(model)}</span>}

            {conversationHost && (
                <DesktopHostBadge host={conversationHost} className="max-w-[260px]" />
            )}

            <span className="flex-1" />

            {conversationHost && <DesktopPermissionModeControl deviceId={conversationHost.deviceId} />}

            <DropdownMenu modal={false}>
                <DropdownMenuTrigger asChild>
                    <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 text-steel hover:text-ink"
                    >
                        <MoreVertical className="size-4" />
                        <span className="sr-only">Conversation actions</span>
                    </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-[260px] px-0 py-[5px]">
                    <DropdownMenuItem
                        onSelect={() => navigate('/chat/new')}
                        className="h-[30px] gap-[9px] px-3 py-0 text-chat-ui whitespace-nowrap sm:hidden"
                    >
                        <Plus className="size-[15px]" />
                        New chat
                    </DropdownMenuItem>
                    <DropdownMenuItem
                        onSelect={() => navigate(linkRoutes.agent(agent.name))}
                        className="h-[30px] gap-[9px] px-3 py-0 text-chat-ui whitespace-nowrap"
                    >
                        <Settings className="size-[15px]" />
                        Agent settings
                    </DropdownMenuItem>
                    {chatId && (
                        <DropdownMenuItem
                            onSelect={() => {
                                window.dispatchEvent(
                                    new CustomEvent('huf:conversation-rename-request', {
                                        detail: { conversationId: chatId },
                                    })
                                );
                            }}
                            className="h-[30px] gap-[9px] px-3 py-0 text-chat-ui whitespace-nowrap"
                        >
                            <Pencil className="size-[15px]" />
                            Rename
                        </DropdownMenuItem>
                    )}
                    {showConversationData && (
                        <DropdownMenuItem
                            onSelect={() => {
                                // Let the menu finish closing before opening the sheet.
                                setTimeout(() => setDataPanelOpen(true), 0);
                            }}
                            className="h-[30px] gap-[9px] px-3 py-0 text-chat-ui whitespace-nowrap"
                        >
                            Conversation data
                        </DropdownMenuItem>
                    )}
                    {chatId && (
                        <DropdownMenuItem
                            disabled={creatingAutomation}
                            onSelect={() => {
                                void handleCreateAutomationFromChat();
                            }}
                            className="h-[30px] gap-[9px] px-3 py-0 text-chat-ui whitespace-nowrap"
                        >
                            <Zap className="size-[15px]" />
                            Create automation from this chat
                        </DropdownMenuItem>
                    )}
                    {chatId && lifecycleActionsFor(conversationStatus).filter((a) => a !== 'delete').map((action) => {
                        const Icon = action === 'archive' ? Archive : action === 'trash' ? Trash2 : Undo2;
                        const label = action === 'archive' ? 'Archive' : action === 'trash' ? 'Move to trash' : 'Restore';
                        return (
                            <DropdownMenuItem
                                key={action}
                                onSelect={() => {
                                    void changeConversationStatus(
                                        chatId,
                                        action as 'archive' | 'trash' | 'restore',
                                        (conversationStatus as 'Active' | 'Archived' | 'Trashed') ?? 'Active'
                                    );
                                }}
                                className="h-[30px] gap-[9px] px-3 py-0 text-chat-ui whitespace-nowrap"
                            >
                                <Icon className="size-[15px]" />
                                {label}
                            </DropdownMenuItem>
                        );
                    })}
                </DropdownMenuContent>
            </DropdownMenu>

            {/* Rendered outside the dropdown: a Sheet must not live inside DropdownMenuContent. */}
            {showConversationData && chatId && (
                <ConversationDataPanel
                    conversationId={chatId}
                    canWrite={agent.conversation_data_api_permission === 'Write'}
                    open={dataPanelOpen}
                    onOpenChange={setDataPanelOpen}
                />
            )}

            <AnalyticsPaneToggle open={analyticsPaneOpen} onToggle={onToggleAnalyticsPane} />
            <ArtifactPaneToggle open={artifactPaneOpen} onToggle={onToggleArtifactPane} />
        </header>
    );
}

interface CollapsedRailClusterProps {
    onExpandRail?: () => void;
    navigate: ReturnType<typeof useNavigate>;
}

/**
 * Spec 28.5: leading icon cluster shown as the first item in the 40px header
 * row when the rail is collapsed — expand rail, Dashboard, New, then a
 * divider before the rest of the header. The spec's prose also lists a
 * Search icon here; it is deliberately omitted because conversation search
 * does not exist in this product yet.
 */
function CollapsedRailCluster({ onExpandRail, navigate }: CollapsedRailClusterProps) {
    return (
        <>
            <button
                type="button"
                onClick={onExpandRail}
                data-rail-opener=""
                className="flex-none text-steel hover:text-ink"
            >
                <PanelLeft className="size-[17px]" />
                <span className="sr-only">Expand sidebar</span>
            </button>
            <button
                type="button"
                onClick={() => navigate('/')}
                className="flex-none text-steel hover:text-ink"
            >
                <ArrowLeft className="size-[17px]" />
                <span className="sr-only">Hub</span>
            </button>
            <button
                type="button"
                onClick={() => navigate('/chat/new')}
                className="hidden flex-none text-steel hover:text-ink sm:block"
            >
                <Plus className="size-[17px]" />
                <span className="sr-only">New chat</span>
            </button>
            <span className="h-4 w-px bg-line" />
        </>
    );
}

interface ArtifactPaneToggleProps {
    open?: boolean;
    onToggle?: () => void;
}

/**
 * The artifact pane toggle glyph (spec section 28): a plain `PanelRight`
 * outline when closed, filled with full-contrast ink when open. Never a
 * vertical "Artifact" tab. Rendered only when `onToggle` is provided, so an
 * agent/conversation with no artifacts never shows an inert control.
 */
function ArtifactPaneToggle({ open, onToggle }: ArtifactPaneToggleProps) {
    if (!onToggle) return null;

    return (
        <Button
            type="button"
            variant="ghost"
            size="icon"
            className={open ? "h-8 w-8 shrink-0 text-ink hover:text-ink" : "h-8 w-8 shrink-0 text-steel hover:text-ink"}
            onClick={onToggle}
        >
            {/* Lucide's PanelRight is a stroke-only outline: its <rect> carries no
                fill attribute, so `fill-current` floods the WHOLE square and the
                glyph stops reading as a panel at all. The spec's filled variant
                fills only the right column, so that column is drawn explicitly. */}
            <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth={2}
                strokeLinecap="round"
                strokeLinejoin="round"
                className="size-[17px]"
                aria-hidden="true"
            >
                <rect x="3" y="3" width="18" height="18" rx="2" />
                <path d="M15 3v18" />
                {open && (
                    <path
                        d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4z"
                        fill="currentColor"
                        stroke="none"
                    />
                )}
            </svg>
            <span className="sr-only">{open ? "Hide artifacts" : "Show artifacts"}</span>
        </Button>
    );
}

interface AnalyticsPaneToggleProps {
    open?: boolean;
    onToggle?: () => void;
}

/**
 * Sibling of `ArtifactPaneToggle`, following its exact shape: ghost icon
 * button, `h-8 w-8`, `text-steel hover:text-ink` when closed / `text-ink`
 * when open, rendered only when `onToggle` is provided so a conversation
 * with no analytics available never shows an inert control.
 */
function AnalyticsPaneToggle({ open, onToggle }: AnalyticsPaneToggleProps) {
    if (!onToggle) return null;

    return (
        <Button
            type="button"
            variant="ghost"
            size="icon"
            className={open ? "h-8 w-8 shrink-0 text-ink hover:text-ink" : "h-8 w-8 shrink-0 text-steel hover:text-ink"}
            onClick={onToggle}
        >
            <BarChart3 className="size-[17px]" strokeWidth={open ? 2.25 : 2} aria-hidden="true" />
            <span className="sr-only">{open ? "Hide analytics" : "Show analytics"}</span>
        </Button>
    );
}

interface AgentSwitcherProps {
    /** Name (doctype id) of the agent currently active in this chat window,
     * or null when no conversation/agent has been resolved yet. */
    currentAgentName: string | null;
    /** HUF Project the resulting new conversation should inherit (spec
     * §9/§22: agent switching never mutates the open conversation, but a
     * switch made from inside a Project must still land in that Project). */
    projectId?: string | null;
    open: boolean;
    onOpenChange: (open: boolean) => void;
    /** Trigger element the popover anchors to and opens from (wrapped `asChild`). */
    children: ReactNode;
}

/** Local-provider name match. There is no "is local" flag on the provider
 * doctype, so this is a heuristic on the provider's display name. */
const LOCAL_PROVIDER_PATTERN = /ollama|local|lm ?studio/i;

interface AgentProviderGroup {
    provider: string;
    agents: ChatAgentItem[];
}

/** Groups agents by provider, local providers first (see
 * `LOCAL_PROVIDER_PATTERN`), then the rest alphabetically. */
function groupAgentsByProvider(agents: ChatAgentItem[]): AgentProviderGroup[] {
    const byProvider = new Map<string, ChatAgentItem[]>();
    for (const agentItem of agents) {
        const provider = agentItem.provider || "Other";
        const bucket = byProvider.get(provider);
        if (bucket) {
            bucket.push(agentItem);
        } else {
            byProvider.set(provider, [agentItem]);
        }
    }

    const providers = Array.from(byProvider.keys());
    providers.sort((a, b) => {
        const aLocal = LOCAL_PROVIDER_PATTERN.test(a);
        const bLocal = LOCAL_PROVIDER_PATTERN.test(b);
        if (aLocal !== bLocal) return aLocal ? -1 : 1;
        return a.localeCompare(b);
    });

    return providers.map((provider) => ({ provider, agents: byProvider.get(provider) ?? [] }));
}

/**
 * Clickable agent name in the chat header. Opens a popover listing the
 * agents available for chat (same `getChatAgents` source as the sidebar's
 * "new chat" picker and the chat-only header) so the user can switch
 * without leaving the conversation view.
 *
 * Picking an agent starts a new chat with that agent rather than mutating
 * the open conversation — conversations are pinned to the agent they were
 * created with (see `useChatAgentIdentity`, which only reads `?agent=` for
 * chats that do not yet have a chatId), so switching mid-conversation has
 * no existing "continue with a different agent" semantics to preserve.
 */
function AgentSwitcher({
    currentAgentName,
    projectId,
    open,
    onOpenChange,
    children,
}: AgentSwitcherProps) {
    const navigate = useNavigate();
    const [agents, setAgents] = useState<ChatAgentItem[]>([]);
    const [loading, setLoading] = useState(false);
    const [loadFailed, setLoadFailed] = useState(false);
    const [reloadNonce, setReloadNonce] = useState(0);
    const [search, setSearch] = useState("");
    const [activeIndex, setActiveIndex] = useState(0);

    useEffect(() => {
        if (!open) return;

        let cancelled = false;
        setLoading(true);
        setLoadFailed(false);

        getChatAgents()
            .then((data) => {
                if (!cancelled) setAgents(data);
            })
            .catch(() => {
                if (!cancelled) setLoadFailed(true);
            })
            .finally(() => {
                if (!cancelled) setLoading(false);
            });

        return () => {
            cancelled = true;
        };
    }, [open, reloadNonce]);

    // Reset the search box each time the picker opens rather than leaving a
    // stale query behind from the last time it was used.
    useEffect(() => {
        if (open) setSearch("");
    }, [open]);

    const handleSelect = (agentName: string) => {
        onOpenChange(false);
        const query = new URLSearchParams({ agent: agentName });
        if (projectId) query.set('project', projectId);
        navigate(`/chat?${query.toString()}`);
    };

    const filteredAgents = useMemo(() => {
        const query = search.trim().toLowerCase();
        if (!query) return agents;
        return agents.filter((agentItem) => {
            const name = (agentItem.agent_name || agentItem.name).toLowerCase();
            const model = (agentItem.model || "").toLowerCase();
            return name.includes(query) || model.includes(query);
        });
    }, [agents, search]);

    const groups = useMemo(() => groupAgentsByProvider(filteredAgents), [filteredAgents]);
    // Visual (grouped) order, so arrow keys walk the list the way it reads.
    const flatAgents = useMemo(() => groups.flatMap((group) => group.agents), [groups]);

    useEffect(() => {
        setActiveIndex(0);
    }, [search, open]);

    useEffect(() => {
        if (!open) return;
        document.getElementById(`agent-option-${activeIndex}`)?.scrollIntoView?.({ block: "nearest" });
    }, [activeIndex, open]);

    const handleSearchKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
        if (flatAgents.length === 0) return;
        if (event.key === "ArrowDown") {
            event.preventDefault();
            setActiveIndex((index) => Math.min(index + 1, flatAgents.length - 1));
        } else if (event.key === "ArrowUp") {
            event.preventDefault();
            setActiveIndex((index) => Math.max(index - 1, 0));
        } else if (event.key === "Home") {
            event.preventDefault();
            setActiveIndex(0);
        } else if (event.key === "End") {
            event.preventDefault();
            setActiveIndex(flatAgents.length - 1);
        } else if (event.key === "Enter") {
            event.preventDefault();
            const picked = flatAgents[activeIndex];
            if (picked) handleSelect(picked.name);
        }
    };

    return (
        <Popover open={open} onOpenChange={onOpenChange}>
            <PopoverTrigger asChild>{children}</PopoverTrigger>
            <PopoverContent
                align="start"
                className="w-[300px] rounded-[12px] border-input p-0 shadow-lg"
            >
                <div className="border-b border-paper-deep p-2">
                    {/* 8px, not rounded-lg: --r-lg is 14px here, which reads as a pill
                        at 28px tall. Spec 28.4 draws a rounded rectangle. */}
                    <div className="flex h-7 items-center gap-[7px] rounded-[8px] bg-paper-deep px-[9px]">
                        <Search className="size-[14px] shrink-0 text-steel-soft" />
                        <input
                            value={search}
                            onChange={(event) => setSearch(event.target.value)}
                            onKeyDown={handleSearchKeyDown}
                            placeholder="Search agents"
                            aria-label="Search agents"
                            role="combobox"
                            aria-expanded="true"
                            aria-controls="agent-switcher-list"
                            aria-activedescendant={flatAgents.length > 0 ? `agent-option-${activeIndex}` : undefined}
                            autoFocus
                            className="w-full min-w-0 bg-transparent text-chat-ui text-ink outline-none placeholder:text-steel-soft"
                        />
                    </div>
                </div>
                {loading ? (
                    <div className="px-3 py-3 text-center text-chat-ui text-steel">Loading agents...</div>
                ) : loadFailed ? (
                    <div role="alert" className="flex flex-col items-center gap-2 px-3 py-3 text-center text-chat-ui text-steel">
                        <span>Could not load agents.</span>
                        <Button type="button" variant="outline" size="sm" onClick={() => setReloadNonce((n) => n + 1)}>
                            Retry
                        </Button>
                    </div>
                ) : groups.length === 0 ? (
                    <div className="px-3 py-3 text-center text-chat-ui text-steel">
                        {search.trim() && agents.length > 0
                            ? `No agents match "${search.trim()}".`
                            : "No chat agents available."}
                    </div>
                ) : (
                    <div id="agent-switcher-list" role="listbox" aria-label="Agents" className="max-h-80 overflow-y-auto pt-1 pb-1.5">
                        {groups.map((group, groupIndex) => (
                            <div key={group.provider}>
                                <div
                                    className={
                                        groupIndex > 0
                                            ? "mt-1 flex h-[22px] items-center px-3 font-mono text-chat-tag uppercase tracking-[0.04em] text-steel-soft"
                                            : "flex h-[22px] items-center px-3 font-mono text-chat-tag uppercase tracking-[0.04em] text-steel-soft"
                                    }
                                >
                                    {group.provider}
                                </div>
                                {group.agents.map((agentItem) => {
                                    const optionIndex = flatAgents.indexOf(agentItem);
                                    const isActive = optionIndex === activeIndex;
                                    const isCurrent = agentItem.name === currentAgentName;
                                    const hasModel = !!agentItem.model;
                                    return (
                                        <button
                                            key={agentItem.name}
                                            id={`agent-option-${optionIndex}`}
                                            role="option"
                                            aria-selected={isCurrent}
                                            tabIndex={-1}
                                            type="button"
                                            onClick={() => handleSelect(agentItem.name)}
                                            onMouseMove={() => setActiveIndex(optionIndex)}
                                            className={
                                                (isCurrent || isActive ? "bg-paper-deep " : "hover:bg-paper-deep ") +
                                                (hasModel ? "" : "opacity-55 ") +
                                                "flex h-[34px] items-center gap-[9px] px-3 text-left"
                                            }
                                        >
                                            <span
                                                className="flex h-5 w-5 flex-none items-center justify-center rounded-[6px] text-chat-glyph text-white"
                                                style={{ backgroundColor: agentItem.agent_color || DEFAULT_AGENT_COLOR }}
                                            >
                                                {getInitials(agentItem.agent_name || agentItem.name)}
                                            </span>
                                            <span className="min-w-0 flex-1 truncate text-chat-ui">
                                                {agentItem.agent_name || agentItem.name}
                                                {agentItem.model && (
                                                    <span className="text-meta text-steel-soft" title={agentItem.model}> {friendlyModelName(agentItem.model)}</span>
                                                )}
                                            </span>
                                            {isCurrent && <Check className="size-[15px] shrink-0 text-ink" />}
                                        </button>
                                    );
                                })}
                            </div>
                        ))}
                    </div>
                )}
            </PopoverContent>
        </Popover>
    );
}
