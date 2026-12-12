import { parseFlowRenderEnvelope, toolResultText } from '@/components/chat/flow-builder-cards/envelope';
import { parseConfirmationRequest } from '@/services/toolConfirmation/toolConfirmationApi';

const DRAFT = 'draft:';

/**
 * What a result is a card OF, independent of the shape it arrived in (live socket event or saved row):
 * an approval by its id, a draft by its flow (a fork and the update after it are one draft), any other
 * flow card by its kind and content. Anything else is its own text.
 */
export function cardSignature(raw: string): string {
  const approval = parseConfirmationRequest(toolResultText(raw));
  if (approval) return `approval:${approval.id}`;
  const envelope = parseFlowRenderEnvelope(raw);
  if (!envelope) return raw;
  const flowId = typeof envelope.data.flow_id === 'string' ? envelope.data.flow_id : '';
  return envelope.kind === 'flow_draft' && flowId ? `${DRAFT}${flowId}` : `${envelope.kind}:${JSON.stringify(envelope.data)}`;
}

/** One card per signature, in first-seen order; a later result for the same draft replaces the earlier one. */
export function dedupeCardResults(raws: string[]): string[] {
  const position = new Map<string, number>();
  const out: string[] = [];
  for (const raw of raws) {
    const sig = cardSignature(raw);
    const at = position.get(sig);
    if (at === undefined) {
      position.set(sig, out.length);
      out.push(raw);
    } else if (sig.startsWith(DRAFT)) {
      out[at] = raw;
    }
  }
  return out;
}
