import { useEffect, useRef, useSyncExternalStore } from 'react';
import { embedApp } from '@/components/flow/palette/embedScope';
import { useFlowContext } from '@/contexts/FlowContext';
import { useFlowPermissions } from '@/hooks/flow/useFlowPermissions';
import { getAppNodeType } from '@/lib/flow-graph/appNodeTypes';
import { nodeKind } from '@/lib/flow-graph/flowValidation';
import type { FlowNode } from '@/types/flow.types';
import { postToHost } from './bridge';
import { applyStepPatch, claimedStep, hostHandles, stepPanelFields, stepPanelValues, subscribeClaim, subscribeStepPatch } from './hostUi';

/** The contract type of a step: an app step's own type, else the built-in kind. */
function stepKind(node: FlowNode): string {
  const cfg = node.data.actionConfig as { type?: string; backend_type?: unknown } | undefined;
  if (cfg?.type === 'unknown' && typeof cfg.backend_type === 'string') return cfg.backend_type;
  return nodeKind(node as never);
}

function fieldsOf(node: FlowNode) {
  const kind = stepKind(node);
  return { kind, fields: stepPanelFields(kind, embedApp(), getAppNodeType(kind)?.config_schema) };
}

/**
 * Contract 1.2 `step_panel`: tells the host which step is selected (with the values its panel may show) and applies
 * the host's `host.step_patch` to the unsaved flow. Returns whether the host shows its panel for the selected step.
 */
export function useHostStepPanel(): boolean {
  const { activeFlow, selectedNodeId, getNode, updateNode } = useFlowContext();
  const { canManage } = useFlowPermissions();
  const enabled = useSyncExternalStore(subscribeClaim, () => hostHandles('step_panel'));
  const claimed = useSyncExternalStore(subscribeClaim, claimedStep);
  const sent = useRef('');
  const node = selectedNodeId ? activeFlow?.nodes.find((n) => n.id === selectedNodeId) : undefined;

  useEffect(() => {
    if (!enabled) return;
    let payload: Parameters<typeof postToHost<'guest.step_selected'>>[1] = { node_id: null };
    if (node && node.data.nodeType === 'action') {
      const { kind, fields } = fieldsOf(node);
      const config = stepPanelValues((node.data.actionConfig ?? {}) as Record<string, unknown>, fields);
      payload = Object.keys(fields).length
        ? { node_id: node.id, type: kind, config, can_edit: canManage }
        : { node_id: node.id, type: kind };
    }
    const key = JSON.stringify(payload);
    if (key === sent.current) return;
    sent.current = key;
    postToHost('guest.step_selected', payload);
  }, [enabled, node, canManage]);

  useEffect(() => subscribeStepPatch((nodeId, patch) => {
    if (!canManage) return;
    const target = getNode(nodeId);
    if (!target || target.data.nodeType !== 'action') return;
    const next = applyStepPatch((target.data.actionConfig ?? {}) as Record<string, unknown>, patch, fieldsOf(target).fields);
    if (!next) return;
    updateNode(nodeId, { data: { ...target.data, actionConfig: next as FlowNode['data']['actionConfig'] } });
  }), [canManage, getNode, updateNode]);

  return enabled && !!claimed && claimed === selectedNodeId;
}
