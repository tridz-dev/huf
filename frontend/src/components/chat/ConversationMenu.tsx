import { useRef, useState } from "react";
import { PencilIcon, GitBranchIcon, PinIcon, PinOffIcon, FolderInputIcon, FolderMinusIcon, ArchiveIcon, Trash2Icon, Undo2Icon } from "lucide-react";
import { toast } from "sonner";
import { ContextMenu, ContextMenuContent, ContextMenuGroup, ContextMenuItem, ContextMenuTrigger } from "../ui/context-menu";
import { pinConversation, unpinConversation, setConversationProject } from "@/services/projectApi";
import { setConversationStatus, hardDeleteConversation } from "@/services/chat/conversationLifecycleApi";
import {
    AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
    AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "../ui/alert-dialog";
import { lifecycleActionsFor, runConversationAction, TARGET_STATUS, type LifecycleAction } from "./lifecycle/conversationActions";
import { MoveToProjectDialog } from "./projects/MoveToProjectDialog";

type ConversationMenuProps ={
    children:React.ReactNode
    conversationId?: string
    isPinned?: boolean
    /** HUF Project this conversation currently belongs to, if any. Drives
     * the spec §13 label switch ("Move to Project…" vs "Move to another
     * Project…") and whether "Remove from Project" is shown at all. */
    currentProject?: string | null
    /** Conversation status; drives which Archive / Trash / Restore / Delete entries show. */
    status?: string | null
    /** Fired after a successful archive / trash / restore / permanent delete. */
    onStatusChange?: (conversationId: string, status: 'Active' | 'Archived' | 'Trashed' | 'Deleted') => void
    onRename?: () => void
    onFork?: () => void
    onPinChange?: (conversationId: string, isPinned: boolean) => void
    /** Fired after the conversation's project changes (move or remove), so
     * the caller can refresh whatever list/view is currently showing it. */
    onProjectChange?: (conversationId: string, project: string | null) => void
}
export default function ConversationMenu({children, conversationId, isPinned, currentProject, status, onStatusChange, onRename, onFork, onPinChange, onProjectChange}:ConversationMenuProps){
    const [moveDialogOpen, setMoveDialogOpen] = useState(false);
    const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);

    function handleRename(e: Event){
        // Don't prevent default - let the menu close naturally
        // Only stop propagation to prevent Link navigation
        e.stopPropagation();
        // Use onSelect instead of onClick - Radix UI handles focus management better with onSelect
        // The menu will close automatically, and we'll focus the input after it closes
        // Call onRename after menu closes (Radix closes menu synchronously on onSelect)
        onRename?.();
    }

    function handleFork(e: Event){
        e.stopPropagation();
        onFork?.();
    }

    async function handleTogglePin(e: Event){
        e.stopPropagation();
        if (!conversationId) return;
        const next = !isPinned;
        const ok = await runConversationAction(
            () => (next ? pinConversation(conversationId) : unpinConversation(conversationId)),
            next ? 'Could not pin conversation' : 'Could not unpin conversation'
        );
        if (ok) onPinChange?.(conversationId, next);
    }

    function handleOpenMoveDialog(e: Event){
        e.stopPropagation();
        setMoveDialogOpen(true);
    }

    async function handleMoveToProject(project: string){
        if (!conversationId) return;
        const ok = await runConversationAction(
            () => setConversationProject(conversationId, project),
            'Could not move conversation to project'
        );
        if (ok) onProjectChange?.(conversationId, project);
    }

    async function handleRemoveFromProject(e: Event){
        e.stopPropagation();
        if (!conversationId) return;
        const ok = await runConversationAction(
            () => setConversationProject(conversationId, null),
            'Could not remove conversation from project'
        );
        if (ok) onProjectChange?.(conversationId, null);
    }

    async function changeStatus(action: Exclude<LifecycleAction, 'delete'>, undoTo?: 'Active'){
        if (!conversationId) return;
        const target = TARGET_STATUS[action];
        const previous = (status as 'Active' | 'Archived' | 'Trashed' | null | undefined) ?? 'Active';
        const ok = await runConversationAction(
            () => setConversationStatus(conversationId, target),
            action === 'restore' ? 'Could not restore conversation'
                : action === 'archive' ? 'Could not archive conversation' : 'Could not move conversation to trash'
        );
        if (!ok) return;
        onStatusChange?.(conversationId, target);
        if (action === 'archive' || action === 'trash') {
            toast(action === 'archive' ? 'Conversation archived' : 'Conversation moved to trash', {
                action: {
                    label: 'Undo',
                    onClick: () => {
                        void runConversationAction(
                            () => setConversationStatus(conversationId, undoTo ?? previous),
                            'Could not undo'
                        ).then((undone) => { if (undone) onStatusChange?.(conversationId, undoTo ?? previous); });
                    },
                },
            });
        } else {
            toast.success('Conversation restored');
        }
    }

    async function confirmDelete(){
        if (!conversationId) return;
        const ok = await runConversationAction(
            () => hardDeleteConversation(conversationId),
            'Could not delete conversation'
        );
        if (ok) {
            setConfirmDeleteOpen(false);
            onStatusChange?.(conversationId, 'Deleted');
            toast.success('Conversation deleted');
        }
    }

    const openerRef = useRef<HTMLElement | null>(null);
    const lifecycle = conversationId ? lifecycleActionsFor(status) : [];

    return (
        <>
        <ContextMenu onOpenChange={(open) => {
            if (open) openerRef.current = document.activeElement as HTMLElement | null;
        }}>
            <ContextMenuTrigger>
                {children}
            </ContextMenuTrigger>
            <ContextMenuContent onCloseAutoFocus={(e) => {
                // Prevent focus from returning to trigger after menu closes
                // This prevents navigation and allows our programmatic focus to work
                e.preventDefault();
                // Esc / dismiss without an action: hand focus back to the row that opened the menu.
                // Actions that move focus themselves (rename) are left alone.
                const opener = openerRef.current;
                requestAnimationFrame(() => {
                    if ((!document.activeElement || document.activeElement === document.body) && opener?.isConnected) opener.focus();
                });
            }}>
            <ContextMenuGroup>
                <ContextMenuItem onSelect={handleFork}>
                    <GitBranchIcon className="w-4 h-4 mr-2"/>
                    Fork
                </ContextMenuItem>
                <ContextMenuItem onSelect={handleRename}>
                    <PencilIcon className="w-4 h-4 mr-2"/>
                    Rename
                </ContextMenuItem>
                {conversationId && (
                    <ContextMenuItem onSelect={handleTogglePin}>
                        {isPinned ? (
                            <PinOffIcon className="w-4 h-4 mr-2"/>
                        ) : (
                            <PinIcon className="w-4 h-4 mr-2"/>
                        )}
                        {isPinned ? 'Unpin' : 'Pin'}
                    </ContextMenuItem>
                )}
                {conversationId && (
                    <ContextMenuItem onSelect={handleOpenMoveDialog}>
                        <FolderInputIcon className="w-4 h-4 mr-2"/>
                        {currentProject ? 'Move to another Project…' : 'Move to Project…'}
                    </ContextMenuItem>
                )}
                {conversationId && currentProject && (
                    <ContextMenuItem onSelect={handleRemoveFromProject}>
                        <FolderMinusIcon className="w-4 h-4 mr-2"/>
                        Remove from Project
                    </ContextMenuItem>
                )}
                {lifecycle.includes('restore') && (
                    <ContextMenuItem onSelect={(e) => { e.stopPropagation(); void changeStatus('restore'); }}>
                        <Undo2Icon className="w-4 h-4 mr-2"/>
                        Restore
                    </ContextMenuItem>
                )}
                {lifecycle.includes('archive') && (
                    <ContextMenuItem onSelect={(e) => { e.stopPropagation(); void changeStatus('archive'); }}>
                        <ArchiveIcon className="w-4 h-4 mr-2"/>
                        Archive
                    </ContextMenuItem>
                )}
                {lifecycle.includes('trash') && (
                    <ContextMenuItem onSelect={(e) => { e.stopPropagation(); void changeStatus('trash'); }}>
                        <Trash2Icon className="w-4 h-4 mr-2"/>
                        Move to trash
                    </ContextMenuItem>
                )}
                {lifecycle.includes('delete') && (
                    <ContextMenuItem
                        className="text-destructive focus:text-destructive"
                        onSelect={(e) => { e.stopPropagation(); setConfirmDeleteOpen(true); }}
                    >
                        <Trash2Icon className="w-4 h-4 mr-2"/>
                        Delete forever…
                    </ContextMenuItem>
                )}
            </ContextMenuGroup>
            </ContextMenuContent>
        </ContextMenu>
        <AlertDialog open={confirmDeleteOpen} onOpenChange={setConfirmDeleteOpen}>
            <AlertDialogContent>
                <AlertDialogHeader>
                    <AlertDialogTitle>Delete this conversation forever?</AlertDialogTitle>
                    <AlertDialogDescription>
                        This cannot be undone. The agent's retention policy must allow permanent deletion.
                    </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                    <AlertDialogCancel>Cancel</AlertDialogCancel>
                    <AlertDialogAction
                        onClick={(e) => { e.preventDefault(); void confirmDelete(); }}
                    >
                        Delete forever
                    </AlertDialogAction>
                </AlertDialogFooter>
            </AlertDialogContent>
        </AlertDialog>
        {conversationId && (
            <MoveToProjectDialog
                open={moveDialogOpen}
                onOpenChange={setMoveDialogOpen}
                currentProject={currentProject}
                onMove={handleMoveToProject}
            />
        )}
        </>
    )
}
