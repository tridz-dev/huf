import type { ApprovalMode, CapabilityKind, CapabilityVisibility } from '@/services/external/capabilityApi';
import { CAPABILITY_KEY_RE, parseSchemaText } from './schemaUtils';

export interface PublishFormValues {
  capability_key: string;
  title: string;
  description: string;
  target_type: CapabilityKind;
  target_name: string;
  input_schema: string;
  output_schema: string;
  requires_approval: ApprovalMode;
  visibility: CapabilityVisibility;
}

export type PublishErrors = Partial<Record<'capability_key' | 'title' | 'target_name' | 'input_schema' | 'output_schema', string>>;

/** Pure validation, so the form and its tests agree. */
export function validatePublishForm(v: PublishFormValues): PublishErrors {
  const errors: PublishErrors = {};
  if (!CAPABILITY_KEY_RE.test(v.capability_key.trim())) {
    errors.capability_key = "Use lowercase letters, digits, '.', '_' or '-' (up to 64 characters).";
  }
  if (!v.title.trim()) errors.title = 'Give the capability a title.';
  if (!v.target_name) errors.target_name = `Choose a ${v.target_type.toLowerCase()} to publish.`;
  const input = parseSchemaText(v.input_schema, { requireObject: true });
  if (!input.ok) errors.input_schema = input.error;
  const output = parseSchemaText(v.output_schema, { requireObject: false });
  if (!output.ok) errors.output_schema = output.error;
  return errors;
}
