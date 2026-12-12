import { call } from '@/lib/frappe-sdk';

export async function getAutomationReferenceDocTypes(): Promise<Array<{ name: string }>> {
  const response = await call.get<{ message: Array<{ name: string }> }>(
    'huf.ai.automation.trigger_metadata.list_reference_doctypes',
  );
  return response.message ?? [];
}
