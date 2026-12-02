import { Field, FieldRow } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import type { GatewayDoc } from '@/services/gatewayApi';

interface Props {
  gateway: GatewayDoc;
  onChange: (patch: Partial<GatewayDoc>) => void;
}

const toInt = (value: string): number | undefined => (value === '' ? undefined : Number(value));

/** Shared-detail retention and the optional Flow sent for messages the agent cannot read. */
export function WhatsAppUnsupportedAndRetention({ gateway, onChange }: Props) {
  return (
    <>
      <Field
        label="Shared details retention (days)"
        hint="How long to keep what a customer shares, such as a location or contact card. Empty keeps it forever."
        size="sm"
      >
        <Input
          type="number"
          min={1}
          value={gateway.inbound_detail_retention_days ?? ''}
          onChange={(e) => onChange({ inbound_detail_retention_days: toInt(e.target.value) })}
        />
      </Field>
      <FieldRow cols={2}>
        <Field
          label="Unsupported message Flow"
          hint="Optional WhatsApp Flow id or name. When set, the once-a-day reply to a message type the agent cannot read is sent as a Flow button instead of text."
          size="sm"
        >
          <Input
            value={gateway.unsupported_reply_flow || ''}
            onChange={(e) => onChange({ unsupported_reply_flow: e.target.value })}
          />
        </Field>
        <Field label="Flow button label" hint="20 characters at most. Default: Continue." size="sm">
          <Input
            maxLength={20}
            disabled={!gateway.unsupported_reply_flow}
            value={gateway.unsupported_reply_flow_cta || ''}
            onChange={(e) => onChange({ unsupported_reply_flow_cta: e.target.value })}
          />
        </Field>
      </FieldRow>
    </>
  );
}
