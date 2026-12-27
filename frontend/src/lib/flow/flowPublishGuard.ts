import type { FlowNode } from '@/types/flow.types';
import { isGatewayKindId } from '../flow-gateway/gatewayWords';

/** Capability needed to publish a flow that has a Data trigger, a chat-message trigger or a web request step (mirrors the server rule). */
export const PUBLISH_SENSITIVE_CAPABILITY = 'flows.publish_sensitive';

/** Narrower capability: publish a flow whose only sensitive step is a chat-message trigger. */
export const PUBLISH_CHAT_CAPABILITY = 'flows.publish_chat';

/** Narrower capability: publish a flow whose Data trigger watches one of Huf's data tables (the flow's own records). */
export const PUBLISH_RECORDS_CAPABILITY = 'flows.publish_records';

const CHAT_FEATURE = 'a chat-message trigger';
const RECORDS_FEATURE = 'a data table trigger';
/** Data tables are stored as "HF <table name>". The server checks the table list; this only decides what the button shows. */
const isDataTableDoctype = (doctype: unknown) => typeof doctype === 'string' && doctype.startsWith('HF ');
const HTTP_TOOL_ID = 'http_request';

/** Plain names of what in the flow needs the publish permission (empty when nothing does). */
export function sensitiveFlowFeatures(nodes: FlowNode[]): string[] {
  const found: string[] = [];
  for (const node of nodes) {
    const data = node.data;
    if (data?.triggerConfig?.type === 'doc-event') {
      const feature = isDataTableDoctype(data.triggerConfig.doctype) ? RECORDS_FEATURE : 'a Data trigger';
      if (!found.includes(feature)) found.push(feature);
    }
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
  canPublishRecords: boolean = canPublishSensitive,
): string | null {
  if (canPublishSensitive) return null;
  const features = sensitiveFlowFeatures(nodes).filter((f) => !(canPublishChat && f === CHAT_FEATURE) && !(canPublishRecords && f === RECORDS_FEATURE));
  if (!features.length) return null;
  return `This flow has ${features.join(' and ')}. Only people allowed to publish flows that read data, answer chat messages or send web requests can publish it. Ask an admin to publish it for you.`;
}
