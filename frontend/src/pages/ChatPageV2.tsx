import { useState, useCallback, useEffect, useRef } from "react";
import { useParams, useNavigate, useSearchParams, useLocation } from "react-router-dom";
import { ChatShellFrame } from "@/components/chat/rail/ChatShellFrame";
import ChatWindow from "@/components/chat/ChatWindowV2";
import { ArtifactPreviewPane } from "@/components/chat/artifacts/ArtifactPreviewPane";
import { PhoneCanvasLayout, type PhoneCanvasView } from "@/components/chat/artifacts/PhoneCanvasLayout";
import { useArtifactPane } from "@/components/chat/useArtifactPane";
import { useConversationArtifacts } from "@/components/chat/useConversationArtifacts";
import { useChatSocket, type OpenArtifactPaneEvent } from "@/hooks/useChatSocket";
import { useIsMobile } from "@/hooks/use-mobile";
import { useKeyboardShortcut } from "@/lib/shortcuts/useKeyboardShortcut";
import { ConversationAnalyticsPane } from "@/components/chat/analytics/ConversationAnalyticsPane";
import { useConversationAnalyticsPane } from "@/components/chat/analytics/useConversationAnalyticsPane";
import { useConversationGate } from "@/components/chat/shell/useConversationGate";
import { isInactiveStatus } from "@/components/chat/shell/conversationGate";
import { CONVERSATION_STATUS_EVENT } from "@/components/chat/shell/statusEvent";
import { ConversationNotFound } from "@/components/chat/shell/ConversationNotFound";
import { InactiveConversationBanner } from "@/components/chat/shell/InactiveConversationBanner";
import {
    clearLastConversation,
    readLastConversation,
    readRailCollapsed,
    shouldRestoreLastConversation,
    writeLastConversation,
    writeRailCollapsed,
} from "@/components/chat/shell/shellPrefs";
import { ProviderKeyNotice } from "@/components/chat/shell/ProviderKeyNotice";
import { useProviderKeyState } from "@/components/chat/shell/useProviderKeyState";
import { useExecutionsAccess } from "@/hooks/permissions/useExecutionsAccess";
import { useRailAutoCollapse } from "@/components/chat/shell/useRailAutoCollapse";
import { useDialogFocus } from "@/hooks/dialog/useDialogFocus";
import { RightPaneTabStrip, type RightPaneTab } from "@/components/chat/analytics/RightPaneTabStrip";

export { ChatPage };
export default ChatPage;

function ChatPage() {
    const navigate = useNavigate();
    const { chatId: routeChatId } = useParams<{ chatId?: string }>();
    const chatId = routeChatId && routeChatId !== "new" ? routeChatId : null;
    const [searchParams] = useSearchParams();

    const isMobile = useIsMobile();
    const isMobileRef = useRef(isMobile);
    isMobileRef.current = isMobile;
    const { gate, reload: reloadGate } = useConversationGate(chatId);
    const providerKeyMissing = useProviderKeyState(chatId, searchParams.get("agent"));
    const [sidebarOpen, setSidebarOpen] = useState(() => !readRailCollapsed());
    // Only the desktop choice is remembered; the mobile drawer always starts closed.
    const toggleSidebar = useCallback(() => {
        setSidebarOpen((prev) => {
            if (!isMobileRef.current) writeRailCollapsed(prev);
            return !prev;
        });
    }, []);
    const artifactPane = useArtifactPane();
    // Analytics is for users who can see all agents (same check as the Executions analytics tab).
    const { canSeeAnalytics } = useExecutionsAccess();
    const [phoneView, setPhoneView] = useState<PhoneCanvasView>("chat");
    const openedName = artifactPane.currentArtifact?.name;
    // Opening an item (click or agent) shows it; chat stays one tap away.
    useEffect(() => {
        if (openedName) setPhoneView("canvas");
    }, [openedName]);
    const analyticsPane = useConversationAnalyticsPane();
    // Which of the two right-pane tenants is currently on screen. Both can be
    // "open" (loaded, data fetched) at once — see useConversationAnalyticsPane
    // and useArtifactPane — but the slot only ever shows one at a time. This
    // tracks the user's last choice so switching tabs doesn't lose state.
    const [visibleRightPane, setVisibleRightPane] = useState<RightPaneTab>("artifact");
    const { artifacts: conversationArtifacts, refetch: refetchArtifacts } =
        useConversationArtifacts(chatId ?? undefined);

    // An agent tool (show_artifact) can open the preview pane on its own
    // initiative, via a `conversation:<id>` socket event - mirrors the
    // click-to-open path from ArtifactsPanel/ArtifactPreviewPane, just
    // triggered server-side instead of by the user.
    const handleOpenArtifactPane = useCallback(
        async (event: OpenArtifactPaneEvent) => {
            if (event.conversation_id !== chatId) return;

            const known = conversationArtifacts.find((a) => a.name === event.artifact_id);
            if (known) {
                artifactPane.open({ name: known.name, title: known.title, artifact_type: known.artifact_type });
                return;
            }

            // Just-created artifact: the last-fetched list is stale. Re-fetch
            // once before giving up, rather than silently doing nothing.
            const refreshed = await refetchArtifacts();
            const found = refreshed.find((a) => a.name === event.artifact_id);
            if (found) {
                artifactPane.open({ name: found.name, title: found.title, artifact_type: found.artifact_type });
            }
        },
        [chatId, conversationArtifacts, refetchArtifacts, artifactPane.open]
    );

    useChatSocket({
        conversationId: chatId,
        onOpenArtifactPane: handleOpenArtifactPane,
    });

    // Auto-close sidebar on mobile, auto-open on desktop
    useEffect(() => {
        setSidebarOpen(isMobile ? false : !readRailCollapsed());
    }, [isMobile]);

    // Bare /chat returns to the last conversation instead of a blank chat (V1-13b).
    const location = useLocation();
    useEffect(() => {
        const last = readLastConversation();
        if (shouldRestoreLastConversation(routeChatId, location.search, last)) {
            navigate(`/chat/${last}`, { replace: true });
        }
    }, [routeChatId, location.search, navigate]);

    // Header archive/trash: leave the chat on every width. The rail does this
    // too on desktop, but it is unmounted behind the drawer on mobile.
    useEffect(() => {
        if (!chatId) return;
        const onStatus = (event: Event) => {
            const detail = (event as CustomEvent<{ conversationId: string; status: string }>).detail;
            if (detail?.conversationId === chatId && isInactiveStatus(detail.status)) navigate("/chat/new");
        };
        window.addEventListener(CONVERSATION_STATUS_EVENT, onStatus);
        return () => window.removeEventListener(CONVERSATION_STATUS_EVENT, onStatus);
    }, [chatId, navigate]);

    // Remember the open conversation; forget one that no longer opens.
    useEffect(() => {
        if (!chatId) return;
        if (gate.kind === 'ok' && !isInactiveStatus(gate.status)) writeLastConversation(chatId);
        else if (gate.kind === 'notfound' || (gate.kind === 'ok' && isInactiveStatus(gate.status))) {
            clearLastConversation(chatId);
        }
    }, [chatId, gate]);

    // Close sidebar on mobile when a conversation is selected
    useEffect(() => {
        if (isMobile && chatId) {
            setSidebarOpen(false);
        }
    }, [isMobile, chatId]);

    // Open analytics pane if ?pane=analytics is in the URL query string
    useEffect(() => {
        if (!chatId) return;

        const hasAnalyticsPaneParam = searchParams.get('pane') === 'analytics';
        if (canSeeAnalytics && hasAnalyticsPaneParam && !analyticsPane.isOpen) {
            analyticsPane.open();
        }
    }, [chatId, analyticsPane, canSeeAnalytics]);

    // The rail, transcript, and artifact pane now coexist as three columns
    // (see design spec section 28.2) — the pane no longer forces the rail
    // closed, reversing the auto-collapse this effect used to do (previously
    // tracked as PLAN_PANE_UX.md item 4).

    // Toggles the artifact preview pane from the header glyph (spec 28): close
    // if open, or open the first available conversation artifact if closed.
    // ChatWindowHeader only renders the toggle when this callback is passed,
    // so callers that end up with no artifacts to show should not pass one -
    // see the conditional prop below.
    const handleToggleArtifactPane = useCallback(() => {
        if (artifactPane.isOpen && visibleRightPane === "artifact") {
            artifactPane.close();
            if (analyticsPane.isOpen) setVisibleRightPane("analytics");
            return;
        }
        if (!artifactPane.isOpen) {
            const first = conversationArtifacts[0];
            if (first) {
                artifactPane.open({ name: first.name, title: first.title, artifact_type: first.artifact_type });
            } else {
                return;
            }
        }
        setVisibleRightPane("artifact");
    }, [artifactPane.isOpen, artifactPane.close, artifactPane.open, analyticsPane.isOpen, conversationArtifacts, visibleRightPane]);

    // Sibling of handleToggleArtifactPane: toggles the conversation analytics
    // pane on/off, switching the shared right-pane slot to show it. Unlike
    // the artifact toggle, analytics has no "pick the first item" step - it
    // always describes the whole open conversation.
    const handleToggleAnalyticsPane = useCallback(() => {
        if (analyticsPane.isOpen && visibleRightPane === "analytics") {
            analyticsPane.close();
            if (artifactPane.isOpen) setVisibleRightPane("artifact");
            return;
        }
        analyticsPane.open();
        setVisibleRightPane("analytics");
    }, [analyticsPane.isOpen, analyticsPane.close, analyticsPane.open, artifactPane.isOpen, visibleRightPane]);

    const handleConversationCreated = useCallback(
        (conversationId: string, agentName?: string) => {
            const event = new CustomEvent("huf:conversation-created", {
                detail: { conversationId, agentName },
            });
            window.dispatchEvent(event);
            navigate(`/chat/${conversationId}`);
        },
        [navigate]
    );

    // The right-pane slot has two independent tenants that can each be
    // loaded ("open") at once but only one is ever on screen: the artifact
    // preview and the conversation analytics pane. When both are open, a
    // thin RightPaneTabStrip is mounted above whichever one is visible so
    // the user can switch without losing the other's state; when only one
    // is open, no strip renders at all (see RightPaneTabStrip.tsx).
    const artifactAvailable = artifactPane.isOpen;
    const analyticsAvailable = analyticsPane.isOpen;
    const effectiveVisiblePane: RightPaneTab =
        visibleRightPane === "artifact" && artifactAvailable
            ? "artifact"
            : visibleRightPane === "analytics" && analyticsAvailable
              ? "analytics"
              : artifactAvailable
                ? "artifact"
                : "analytics";
    const rightPaneVisible = artifactAvailable || analyticsAvailable;
    useRailAutoCollapse({ enabled: !isMobile, paneOpen: rightPaneVisible, railOpen: sidebarOpen, setRailOpen: setSidebarOpen });
    // On phones the artifact lives in PhoneCanvasLayout; the fixed sheet only
    // carries the analytics pane (?pane=analytics).
    const sheetPaneVisible = rightPaneVisible && !(isMobile && effectiveVisiblePane === "artifact");
    // Full viewport width when the pane is a mobile sheet.
    const paneWidth = isMobile && typeof window !== "undefined" ? window.innerWidth : artifactPane.width;
    const showRightPaneTabs = artifactAvailable && analyticsAvailable;

    // "/" focuses the composer when focus is not already in a field (V4-15).
    // ChatInput's imperative handle only exposes send(), so the textarea is
    // found in the DOM (placeholder / data attribute). L-COMPOSER: adding
    // data-chat-composer to that textarea would make this lookup robust.
    useKeyboardShortcut(
        { key: "/", mod: false, alt: false },
        () => {
            if (document.querySelector('[role="dialog"]:not([data-pane-sheet]),[role="alertdialog"],[role="menu"]')) return;
            const composer = document.querySelector<HTMLTextAreaElement>(
                'textarea[data-chat-composer], textarea[placeholder^="Write a message"]'
            );
            if (composer && !composer.disabled && composer.offsetParent !== null) composer.focus();
        },
        { alwaysAllowKeys: [] }
    );

    // On mobile the pane is a full-screen sheet: trap focus inside it and
    // hand focus back to whatever opened it (chip / header toggle) on close.
    const sheetRef = useRef<HTMLDivElement>(null);
    useDialogFocus(isMobile && sheetPaneVisible, sheetRef);

    // Esc closes the right pane, unless a menu/dialog/popover has it or focus is in a field.
    // The mobile sheet is itself role=dialog, so it is excluded from the check.
    useKeyboardShortcut(
        { key: "Escape" },
        (event) => {
            // A fullscreen artifact card (ArtifactRenderer) or a menu/dialog already took this Esc.
            if (event.defaultPrevented) return false;
            if (document.querySelector('[role="dialog"]:not([data-pane-sheet]),[role="alertdialog"],[role="menu"],[role="listbox"]')) return false;
            if (artifactPane.isOpen) artifactPane.close();
            if (analyticsPane.isOpen) analyticsPane.close();
        },
        { enabled: rightPaneVisible, alwaysAllowKeys: [] }
    );

    // The artifact/analytics pane renders as a third column, a sibling of
    // the rail and the chat window - passed to ChatShellFrame as `rightPane`
    // so the shared shell doesn't swallow it into the middle flex area.
    // Produced files surface inline via the transcript's Outputs card (see
    // OutputsCard.tsx, spec section 28.2) instead of a permanent right-hand
    // list. Hidden on mobile to avoid crowding the chat window.
    const chatWindow = (
            <ChatWindow
                chatId={chatId}
                onConversationCreated={handleConversationCreated}
                onToggleSidebar={isMobile ? toggleSidebar : undefined}
                railCollapsed={!sidebarOpen}
                onExpandRail={toggleSidebar}
                artifactPaneOpen={artifactAvailable}
                onToggleArtifactPane={
                    (artifactAvailable || conversationArtifacts.length > 0)
                        ? handleToggleArtifactPane
                        : undefined
                }
                artifacts={conversationArtifacts}
                onOpenArtifact={artifactPane.open}
                activeArtifactName={artifactPane.currentArtifact?.name}
                analyticsPaneOpen={analyticsAvailable}
                onToggleAnalyticsPane={canSeeAnalytics && !isMobile && chatId ? handleToggleAnalyticsPane : undefined}
            />
    );

    return (
        <ChatShellFrame
            sidebarOpen={sidebarOpen}
            onToggleSidebar={toggleSidebar}
            rightPane={
                sheetPaneVisible ? (
                    <div
                        ref={sheetRef}
                        className={
                            isMobile
                                ? "fixed inset-0 z-50 flex flex-col overflow-hidden bg-background pt-[env(safe-area-inset-top)] [&>div]:max-w-full"
                                : "flex h-full flex-col"
                        }
                        {...(isMobile
                            ? { role: "dialog", "aria-modal": true, "aria-label": "Artifact preview", "data-pane-sheet": "" }
                            : {})}
                    >
                        {showRightPaneTabs && (
                            <RightPaneTabStrip
                                active={effectiveVisiblePane}
                                onSelect={setVisibleRightPane}
                                width={paneWidth}
                            />
                        )}
                        {effectiveVisiblePane === "artifact" ? (
                            <ArtifactPreviewPane
                                artifact={artifactPane.currentArtifact}
                                onClose={artifactPane.close}
                                width={paneWidth}
                                onWidthChange={artifactPane.setWidth}
                                artifacts={conversationArtifacts}
                                onSelectArtifact={artifactPane.open}
                            />
                        ) : (
                            <ConversationAnalyticsPane
                                conversationId={chatId}
                                onClose={analyticsPane.close}
                                width={paneWidth}
                                onWidthChange={artifactPane.setWidth}
                            />
                        )}
                    </div>
                ) : null
            }
        >
            {gate.kind === "notfound" || gate.kind === "error" ? (
                <ConversationNotFound variant={gate.kind} onRetry={reloadGate} />
            ) : (
                <div className="flex h-full flex-col">
                    {providerKeyMissing !== null && (
                        <ProviderKeyNotice provider={providerKeyMissing || null} className="mx-4 mt-3 flex-none" />
                    )}
                    {chatId && gate.kind === "ok" && isInactiveStatus(gate.status) && (
                        <InactiveConversationBanner conversationId={chatId} status={gate.status} />
                    )}
                    <div className="min-h-0 flex-1">
                        {isMobile ? (
                            <PhoneCanvasLayout
                                view={phoneView}
                                onViewChange={setPhoneView}
                                canvasTitle={artifactPane.currentArtifact?.title}
                                chat={chatWindow}
                                canvas={
                                    artifactAvailable ? (
                                        <ArtifactPreviewPane
                                            mode="sheet"
                                            artifact={artifactPane.currentArtifact}
                                            onClose={artifactPane.close}
                                            onBack={() => setPhoneView("chat")}
                                            width={artifactPane.width}
                                            onWidthChange={artifactPane.setWidth}
                                            artifacts={conversationArtifacts}
                                            onSelectArtifact={artifactPane.open}
                                        />
                                    ) : null
                                }
                            />
                        ) : (
                            chatWindow
                        )}
                    </div>
                </div>
            )}
        </ChatShellFrame>
    );
}
