import { useCallback, type Dispatch, type RefObject, type SetStateAction } from "react";
import { toast } from "sonner";
import { uploadFileAttachment } from "@/services/chatApi";
import { getFrappeErrorMessage } from "@/lib/frappe-error";
import { LIMIT_REASON_PREFIX, limitToastText, planAdd } from '../guards/attachments';
import { useUploadCapabilities } from '../useUploadCapabilities';

export interface PendingFile {
    id: string;
    file: File;
    name: string;
    fileId?: string;
    fileUrl?: string;
    status: 'uploading' | 'ready' | 'error';
    error?: string;
}

interface StagedFilesArgs {
    agentName: string;
    agentModel?: string | null;
    allowFileUpload: boolean;
    maxUploadSizeMb?: number | null;
    uploadCaps: ReturnType<typeof useUploadCapabilities>;
    pendingFiles: PendingFile[];
    setPendingFiles: Dispatch<SetStateAction<PendingFile[]>>;
    readFileAsBase64: (file: File) => Promise<string>;
    textareaRef: RefObject<HTMLTextAreaElement | null>;
}

/** Staged attachments: each uploads on its own; picker, drop and paste all come through addFiles. */
export function useStagedFiles({ agentName, agentModel, allowFileUpload, maxUploadSizeMb, uploadCaps, pendingFiles, setPendingFiles, readFileAsBase64, textareaRef }: StagedFilesArgs) {
    const patchPending = useCallback((id: string, patch: Partial<PendingFile>) => {
        // A file the user removed mid-upload is simply not found: its late result is dropped.
        setPendingFiles((prev) => prev.map((f) => (f.id === id ? { ...f, ...patch } : f)));
    }, []);

    const uploadOne = useCallback(async (item: PendingFile) => {
        if (!agentName) return;
        try {
            const b64 = await readFileAsBase64(item.file);
            const res = await uploadFileAttachment({
                filename: item.name,
                b64data: b64,
                agent: agentName,
            });
            if (!res?.success || !res.file_id) {
                patchPending(item.id, {
                    status: 'error',
                    error: typeof res?.error === 'string'
                        ? res.error
                        : getFrappeErrorMessage(res?.error) || 'Upload failed',
                });
                return;
            }
            patchPending(item.id, { fileId: res.file_id, fileUrl: res.file_url, status: 'ready', error: undefined });
            textareaRef.current?.focus();
        } catch (err) {
            patchPending(item.id, {
                status: 'error',
                error: getFrappeErrorMessage(err) || (err instanceof Error ? err.message : 'Upload failed'),
            });
        }
    }, [agentName, readFileAsBase64, patchPending]);

    // Picker, drop and paste all come through here.
    const addFiles = useCallback((files: File[]) => {
        if (!files.length || !agentName) return;
        if (!allowFileUpload) {
            toast.error('File uploads are disabled for this agent.');
            return;
        }
        const plan = planAdd(pendingFiles, files, {
            caps: uploadCaps,
            maxMb: maxUploadSizeMb ?? 25,
            modelLabel: agentModel,
        });
        const limitToast = limitToastText(plan.rejected);
        if (limitToast) toast.error(limitToast.title, { description: limitToast.description });
        const otherRejected = plan.rejected.filter((r) => !r.reason.startsWith(LIMIT_REASON_PREFIX));
        for (const r of otherRejected) toast.error(r.reason, { description: otherRejected.length > 1 ? r.name : undefined });
        if (!plan.accepted.length) return;
        const items: PendingFile[] = plan.accepted.map((file) => ({
            id: `f-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
            file,
            name: file.name,
            status: 'uploading',
        }));
        setPendingFiles((prev) => [...prev, ...items]);
        items.forEach((item) => void uploadOne(item));
    }, [agentName, allowFileUpload, pendingFiles, uploadCaps, maxUploadSizeMb, agentModel, uploadOne]);

    const handleFileSelected = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
        const files = Array.from(e.target.files ?? []);
        e.target.value = '';
        addFiles(files);
    }, [addFiles]);

    const removePending = useCallback((id: string) => {
        setPendingFiles((prev) => prev.filter((f) => f.id !== id));
    }, []);

    // Retry: re-upload when the upload failed, otherwise (the send failed) just make the staged file sendable again.
    const retryPending = useCallback((id: string) => {
        const item = pendingFiles.find((f) => f.id === id);
        if (!item) return;
        if (item.fileId) {
            patchPending(id, { status: 'ready', error: undefined });
            return;
        }
        patchPending(id, { status: 'uploading', error: undefined });
        void uploadOne({ ...item, status: 'uploading', error: undefined });
    }, [pendingFiles, patchPending, uploadOne]);

    return { patchPending, addFiles, handleFileSelected, removePending, retryPending };
}
