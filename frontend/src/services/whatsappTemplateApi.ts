import { call } from '@/lib/frappe-sdk';

/** One structured value the user fills in for a WhatsApp template parameter. */
export interface WhatsAppTemplateParam {
  id: string;
  /** Which part of the template this parameter fills — WhatsApp's own component vocabulary. */
  component: 'header' | 'body' | 'button';
  /** 1-based position within that component (WhatsApp templates number their placeholders). */
  index: number;
  value: string;
}

export interface SendWhatsAppTemplateInput {
  to: string;
  templateName: string;
  languageCode: string;
  params: WhatsAppTemplateParam[];
  phoneNumberId?: string;
  accessToken?: string;
}

export interface SendWhatsAppTemplateResult {
  success: boolean;
  data?: unknown;
  error?: string;
}

/**
 * Build the WhatsApp Cloud API `template.components` array from the
 * composer's structured parameter rows — the "structured way to supply
 * template parameters" GW-36 calls for, so nobody hand-writes this JSON.
 */
export function buildTemplateComponents(params: WhatsAppTemplateParam[]): Array<Record<string, unknown>> {
  const byComponent = new Map<string, WhatsAppTemplateParam[]>();
  for (const param of params) {
    if (!param.value.trim()) continue;
    const list = byComponent.get(param.component) || [];
    list.push(param);
    byComponent.set(param.component, list);
  }

  const components: Array<Record<string, unknown>> = [];
  for (const [component, rows] of byComponent.entries()) {
    const sorted = [...rows].sort((a, b) => a.index - b.index);
    if (component === 'button') {
      // Each button parameter is its own component entry, addressed by sub_type + index.
      for (const row of sorted) {
        components.push({
          type: 'button',
          sub_type: 'quick_reply',
          index: String(row.index),
          parameters: [{ type: 'text', text: row.value }],
        });
      }
    } else {
      components.push({
        type: component,
        parameters: sorted.map((row) => ({ type: 'text', text: row.value })),
      });
    }
  }
  return components;
}

/**
 * GW-36 (UI-only half): send a WhatsApp template through the structured
 * composer. Not verified against a real WhatsApp Business Account credential
 * or a real approved template — none is available; see
 * HUF_INTEGRATIONS_GATEWAYS_TODO.md GW-36 for what real-credential
 * verification still needs to happen before this is production-proven.
 */
export async function sendWhatsAppTemplatePreview(
  input: SendWhatsAppTemplateInput
): Promise<SendWhatsAppTemplateResult> {
  const components = buildTemplateComponents(input.params);
  const raw = await call.post('huf.ai.tools.whatsapp.send_template_preview', {
    to: input.to,
    template_name: input.templateName,
    language_code: input.languageCode,
    components: components.length ? JSON.stringify(components) : undefined,
    phone_number_id: input.phoneNumberId,
    access_token: input.accessToken,
  });
  const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw;
  return parsed as SendWhatsAppTemplateResult;
}
