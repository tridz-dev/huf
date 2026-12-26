import type { FlowNode } from '@/types/flow.types';
import { isGatewayKindId } from '../flow-gateway/gatewayWords';

/** Capability needed to publish a flow that has a Data trigger, a chat-message trigger or a web request step (mirrors the server rule). */
export const PUBLISH_SENSITIVE_CAPABILITY = 'flows.publish_sensitive';

/** Narrower capability: publish a flow whose only sensitive step is a chat-message trigger. */
export const PUBLISH_CHAT_CAPABILITY = 'flows.publish_chat';

const CHAT_FEATURE = 'a chat-message trigger';
const HTTP_TOOL_ID = 'http_request';

/** Plain names of what in the flow needs the publish permission (empty when nothing does). */
export function sensitiveFlowFeatures(nodes: FlowNode[]): string[] {
  const found: string[] = [];
  for (const node of nodes) {
    const data = node.data;
    if (data?.triggerConfig?.type === 'doc-event' && !found.includes('a Data trigger')) found.push('a Data trigger');
    if (isGatewayKindId(data?.triggerConfig?.type) && !found.includes(CHAT_FEATURE)) found.push(CHAT_FEATURE);
    const action = data?.actionConfig;
    if (action?.type === 'tool-call' && action.tool_id === HTTP_TOOL_ID && !found.includes('a web request step')) {
      found.push('a web request step');
    }
  }
  return found;
}

/** Why Publish is disabled for this user, or null when they may publish. */
export function publishBlockedReason(
  nodes: FlowNode[],
  canPublishSensitive: boolean,
  canPublishChat: boolean = canPublishSensitive,
): string | null {
  if (canPublishSensitive) return null;
  const features = sensitiveFlowFeatures(nodes).filter((f) => !(canPublishChat && f === CHAT_FEATURE));
  if (!features.length) return null;
  return `This flow has ${features.join(' and ')}. Only people allowed to publish flows that read data, answer chat messages or send web requests can publish it. Ask an admin to publish it for you.`;
}
