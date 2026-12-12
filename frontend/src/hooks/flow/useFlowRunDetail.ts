import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { Dispatch, SetStateAction } from 'react';
import { flowService } from '../../services/flowService';
import type { FlowRunDetail } from '../../services/flowApi';
import { onRunChanged } from '../../lib/flow-run/runChanged';
import { runCanStillChange } from '../../lib/flow-run/runCanStillChange';
import { useFlowRunRoom } from './useFlowRunRoom';

type Selection = { runId: string | null };
type SelectedValue<T> = { selection: Selection; value: T };

/** One flow run's details, refreshed every 2 s while the run can still change. */
export function useFlowRunDetail(runId: string | null) {
    const [initialPending, setInitialPending] = useState<SelectedValue<boolean> | null>(null);
    const [actionBusy, setActionBusy] = useState<SelectedValue<boolean> | null>(null);
    const [selectedRun, setSelectedRun] = useState<SelectedValue<FlowRunDetail> | null>(null);
    const selectionRef = useRef<Selection>({ runId });
    const [renderSelection, setRenderSelection] = useState(selectionRef.current);
    const requestSerialRef = useRef(0);
    const inFlightRef = useRef<{ selection: Selection; count: number } | null>(null);
    useFlowRunRoom(runId);

    useLayoutEffect(() => {
        const selection = { runId };
        selectionRef.current = selection;
        setRenderSelection(selection);
        return () => {
            if (selectionRef.current === selection) {
                selectionRef.current = { runId: null };
            }
        };
    }, [runId]);

    const isCurrentSelection = useCallback((selection: Selection) => selectionRef.current === selection, []);

    const fetchRun = useCallback(async (selection: Selection) => {
        if (!selection.runId || !isCurrentSelection(selection)) return null;
        const requestSerial = ++requestSerialRef.current;
        const inFlight = inFlightRef.current;
        if (inFlight?.selection === selection) inFlight.count += 1;
        else inFlightRef.current = { selection, count: 1 };
        try {
            const data = await flowService.getFlowRun(selection.runId);
            if (
                data
                && isCurrentSelection(selection)
                && requestSerial === requestSerialRef.current
                && data.flow_run_id === selection.runId
            ) {
                setSelectedRun({ selection, value: data });
            }
            return data;
        } finally {
            const current = inFlightRef.current;
            if (current?.selection === selection) {
                current.count -= 1;
                if (current.count === 0) inFlightRef.current = null;
            }
        }
    }, [isCurrentSelection]);

    useEffect(() => {
        const selection = selectionRef.current;
        if (!selection.runId) return;
        setInitialPending({ selection, value: true });
        async function load() {
            try {
                await fetchRun(selection);
            } catch (err) {
                if (isCurrentSelection(selection)) console.error(err);
            } finally {
                setInitialPending((previous) => previous?.selection === selection
                    ? { selection, value: false }
                    : previous);
            }
        }
        void load();
    }, [runId, fetchRun, isCurrentSelection]);

    const run = renderSelection.runId === runId && selectedRun?.selection === renderSelection
        ? selectedRun.value
        : null;
    const loading = renderSelection.runId === runId
        && ((initialPending?.selection === renderSelection && initialPending.value)
            || (actionBusy?.selection === renderSelection && actionBusy.value));

    // Keep the run copy current while active; skip a tick if its previous request is still outstanding.
    const active = runCanStillChange(run?.status);
    useEffect(() => {
        const selection = selectionRef.current;
        if (!selection.runId || !active) return;
        const timer = setInterval(async () => {
            const inFlight = inFlightRef.current;
            if (inFlight?.selection === selection && inFlight.count > 0) return;
            try {
                await fetchRun(selection);
            } catch (err) {
                if (isCurrentSelection(selection)) console.error(err);
            }
        }, 2000);
        return () => clearInterval(timer);
    }, [runId, active, fetchRun, isCurrentSelection]);

    // A decision from another view should refresh this copy immediately.
    useEffect(() => {
        const selection = selectionRef.current;
        if (!selection.runId) return;
        return onRunChanged(selection.runId, async () => {
            try {
                await fetchRun(selection);
            } catch (err) {
                if (isCurrentSelection(selection)) console.error(err);
            }
        });
    }, [runId, fetchRun, isCurrentSelection]);

    const setLoading: Dispatch<SetStateAction<boolean>> = useCallback((value) => {
        const selection = renderSelection;
        if (!selection.runId || !isCurrentSelection(selection)) return;
        setActionBusy((previous) => {
            if (!isCurrentSelection(selection)) return previous;
            const nextValue = typeof value === 'function' ? value(previous?.selection === selection ? previous.value : false) : value;
            return { selection, value: nextValue };
        });
    }, [renderSelection, isCurrentSelection]);

    const refreshRun = useCallback(async () => {
        const selection = renderSelection;
        if (!selection.runId || !isCurrentSelection(selection)) return;
        await fetchRun(selection);
    }, [renderSelection, fetchRun, isCurrentSelection]);

    return { run, loading, setLoading, refreshRun };
}
