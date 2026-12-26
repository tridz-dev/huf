/**
 * Published MCP capabilities: what Huf exposes to external MCP clients.
 *
 * Records are read and written through the MCP Published Capability doctype, so Frappe
 * permissions and the doctype's own validation (publisher role, schema checks) always apply.
 * Status and approval-request reads come from huf.ai.external.ui_api.
 */
import { call, db } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';
import { resourceCache } from '@/lib/resource-cache';
import { doctype } from '@/data/doctypes';
import { listApiKeys } from '../developerApi';

/** Mark every capability list, approval and recent-request read stale so mounted panels refetch and others reload on next view. */
export function invalidateCapabilityData(): void {
  resourceCache.invalidate(['mcp-capabilities']);
}

export type CapabilityKind = 'Procedure' | 'Flow' | 'Agent' | 'Knowledge';
export type ApprovalMode = 'Never' | 'Always' | 'Per Policy';
export type CapabilityVisibility = 'Private' | 'Role' | 'Site';
export type ClientType = 'Huf API Key' | 'OAuth Client' | 'External Agent Connection';
export type RequestState = 'pending' | 'approved' | 'denied' | 'expired' | 'executed' | 'failed';

export const CAPABILITY_KINDS: CapabilityKind[] = ['Procedure', 'Flow', 'Agent', 'Knowledge'];

export interface CapabilityClient {
  client_type: ClientType;
  client_ref: string;
  notes?: string;
}

export interface PublishedCapability {
  name: string;
  capability_key: string;
  title: string;
  description?: string;
  enabled: 0 | 1;
  target_type: CapabilityKind;
  target_name: string;
  visibility: CapabilityVisibility;
  requires_approval: ApprovalMode;
  input_schema?: string | null;
  output_schema?: string | null;
  max_calls_per_hour?: number;
  clients?: CapabilityClient[];
  modified?: string;
}

export interface PublishInput {
  capability_key: string;
  title: string;
  description?: string;
  target_type: CapabilityKind;
  target_name: string;
  input_schema?: string;
  output_schema?: string;
  requires_approval: ApprovalMode;
  visibility: CapabilityVisibility;
}

export interface PublishingStatus {
  enabled: boolean;
  can_manage: boolean;
  can_view_all_requests: boolean;
}

/** A request told in words instead of arguments (Huf's own actions, such as publishing a page). */
export interface RequestCard {
  title: string;
  facts: { label: string; value: string }[];
  preview_url: string | null;
  /** Some details were too long to show in full. */
  shortened: boolean;
}

export interface CapabilityRequest {
  id: string;
  capability: string;
  state: RequestState;
  requested_by: string;
  requested_at: string | null;
  expires_at: string | null;
  decision: 'Approved' | 'Denied' | null;
  decided_by: string | null;
  decided_at: string | null;
  error: string | null;
  arguments: Record<string, unknown>;
  card?: RequestCard | null;
}

export interface TargetOption {
  value: string;
  label: string;
}

export interface ClientOption extends TargetOption {
  type: ClientType;
}

const LIST_FIELDS = [
  'name', 'capability_key', 'title', 'description', 'enabled', 'target_type', 'target_name',
  'visibility', 'requires_approval', 'input_schema', 'output_schema', 'max_calls_per_hour', 'modified',
];

export async function getPublishingStatus(): Promise<PublishingStatus> {
  try {
    const res = await call.get('huf.ai.external.ui_api.get_capability_publishing_status');
    return res.message as PublishingStatus;
  } catch (error) {
    handleFrappeError(error, 'Error loading publishing status');
  }
}

export async function listCapabilities(): Promise<PublishedCapability[]> {
  try {
    return (await db.getDocList(doctype['MCP Published Capability'], {
      fields: LIST_FIELDS,
      orderBy: { field: 'modified', order: 'desc' },
      limit: 200,
    })) as PublishedCapability[];
  } catch (error) {
    handleFrappeError(error, 'Error loading published capabilities');
  }
}

export async function getCapability(name: string): Promise<PublishedCapability> {
  try {
    return (await db.getDoc(doctype['MCP Published Capability'], name)) as PublishedCapability;
  } catch (error) {
    handleFrappeError(error, `Error loading capability ${name}`);
  }
}

export async function publishCapability(input: PublishInput): Promise<PublishedCapability> {
  try {
    const data = {
      ...input,
      input_schema: input.input_schema || undefined,
      output_schema: input.output_schema || undefined,
      enabled: 0,
    };
    return (await db.createDoc(doctype['MCP Published Capability'], data)) as { name: string } as PublishedCapability;
  } catch (error) {
    handleFrappeError(error, 'Error publishing capability');
  }
}

export async function setCapabilityEnabled(name: string, enabled: boolean): Promise<void> {
  try {
    await db.updateDoc(doctype['MCP Published Capability'], name, { enabled: enabled ? 1 : 0 });
  } catch (error) {
    handleFrappeError(error, `Error updating capability ${name}`);
  }
}

export async function deleteCapability(name: string): Promise<void> {
  try {
    await db.deleteDoc(doctype['MCP Published Capability'], name);
  } catch (error) {
    handleFrappeError(error, `Error deleting capability ${name}`);
  }
}

/** Replace the authorized clients of a capability. */
export async function saveCapabilityClients(name: string, clients: CapabilityClient[]): Promise<void> {
  try {
    await db.updateDoc(doctype['MCP Published Capability'], name, {
      clients: clients.map((c) => ({
        client_type: c.client_type,
        client_ref: c.client_ref.trim(),
        notes: c.notes || undefined,
      })),
    });
  } catch (error) {
    handleFrappeError(error, `Error saving clients for ${name}`);
  }
}

const TARGET_SOURCES: Record<CapabilityKind, { doctype: string; label: string; filters?: unknown[] }> = {
  Procedure: { doctype: doctype['Agent Procedure'], label: 'procedure_name', filters: [['status', '=', 'Active']] },
  Flow: { doctype: doctype['Flow Definition'], label: 'flow_name' },
  Agent: { doctype: doctype.Agent, label: 'agent_name' },
  Knowledge: { doctype: doctype['Knowledge Source'], label: 'source_name' },
};

/** Existing records a capability can be published from. */
export async function listTargets(kind: CapabilityKind): Promise<TargetOption[]> {
  const source = TARGET_SOURCES[kind];
  try {
    const rows = (await db.getDocList(source.doctype, {
      fields: ['name', source.label],
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      filters: source.filters as any,
      orderBy: { field: 'modified', order: 'desc' },
      limit: 200,
    })) as Array<Record<string, string>>;
    return rows.map((r) => ({ value: r.name, label: r[source.label] || r.name }));
  } catch (error) {
    handleFrappeError(error, `Error loading ${kind.toLowerCase()} list`);
  }
}

/** Huf API keys and OAuth clients that can be authorized. OAuth clients are best effort. */
export async function listClientOptions(): Promise<ClientOption[]> {
  const options: ClientOption[] = [];
  try {
    for (const key of await listApiKeys()) {
      options.push({ type: 'Huf API Key', value: key.key_id, label: key.label || key.key_id });
    }
  } catch {
    /* the list still works with typed names */
  }
  try {
    const rows = (await db.getDocList('OAuth Client', {
      fields: ['name', 'app_name'],
      limit: 100,
    })) as Array<{ name: string; app_name?: string }>;
    for (const r of rows) options.push({ type: 'OAuth Client', value: r.name, label: r.app_name || r.name });
  } catch {
    /* the viewer may not be able to read OAuth clients */
  }
  return options;
}

export async function listCapabilityRequests(params?: {
  state?: RequestState;
  capability?: string;
  limit?: number;
}): Promise<{ requests: CapabilityRequest[]; scope: 'all' | 'own' }> {
  try {
    const res = await call.get('huf.ai.external.ui_api.list_capability_requests', params ?? {});
    return res.message as { requests: CapabilityRequest[]; scope: 'all' | 'own' };
  } catch (error) {
    handleFrappeError(error, 'Error loading capability requests');
  }
}

/** Approve or deny a request. Only the requesting user may decide, from this app. */
export async function decideCapabilityRequest(id: string, approve: boolean): Promise<void> {
  try {
    await call.post('huf.ai.tool_confirmation.decide', { id, approve: approve ? 1 : 0 });
  } catch (error) {
    handleFrappeError(error, 'Error recording decision');
  }
}
