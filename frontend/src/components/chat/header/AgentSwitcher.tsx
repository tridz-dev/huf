import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useNavigate} from "react-router-dom";
import { friendlyModelName } from '@/lib/display/modelName';
import {
    Check,
    Search,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { getInitials } from "@/utils/getInitials";
import { getChatAgents, type ChatAgentItem } from "@/services/agentApi";
import { DEFAULT_AGENT_COLOR } from "@/data/color";
import { Input } from "@/components/ui/input";

// Per-agent colour is data, not a design token.
const agentGlyphStyle = (color?: string | null) => ({ backgroundColor: color || DEFAULT_AGENT_COLOR });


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
export function AgentSwitcher({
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
                        <Input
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
                            className="h-auto w-full min-w-0 rounded-none border-0 bg-transparent p-0 text-chat-ui text-ink shadow-none placeholder:text-steel-soft focus-visible:border-0 focus-visible:ring-0"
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
                                                style={agentGlyphStyle(agentItem.agent_color)}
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
