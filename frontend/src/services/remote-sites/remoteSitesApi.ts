/** API for the "Connect a Frappe site" wizard. Secrets are sent once and never returned. */

import { call } from '@/lib/frappe-sdk';

const BASE = 'huf.api.remote_sites';

export type RemoteTier = 'read-only' | 'data' | 'designer' | 'builder' | '';

export interface RemoteSite {
  name: string;
  site_name: string;
  site_url: string;
  created?: 0 | 1;
}

export interface RemoteCredential {
  name: string;
  site: string;
  label: string;
  tier: RemoteTier;
  tier_label: string;
  bindable: boolean;
  error_code: string;
  friendly_message: string;
  remote_user: string;
  remote_roles: string[];
  probed_at?: string;
  revoked?: 0 | 1;
  /** Set by save_credential: 0 when the key was not stored (see error_code). */
  stored?: 0 | 1;
  agents?: AgentBinding[];
  reasons?: string[];
  readable_doctypes?: string[];
  writable_doctypes?: string[];
}

export interface AgentBinding {
  agent: string;
  agent_name: string;
  credential: string;
  enabled: 0 | 1;
  tool_mode: ToolMode;
  require_write_approval: 0 | 1;
}

export interface RemoteSiteRow extends RemoteSite {
  status?: string;
  enabled?: 0 | 1;
  last_error_code?: string;
  credentials: RemoteCredential[];
}

export interface AgentRemoteSite extends AgentBinding {
  site: string;
  site_name: string;
  remote_user: string;
  tier: RemoteTier;
  tier_label: string;
  revoked: 0 | 1;
  error_code?: string;
  friendly_message?: string;
  can_manage: 0 | 1;
}

export interface ProbeResult {
  tier: RemoteTier;
  tier_label?: string;
  bindable: boolean;
  error_code: string;
  friendly_message: string;
  remote_user?: string;
  remote_roles?: string[];
  reasons: string[];
  /** Optional detail for the identity card; absent on older servers. */
  user_full_name?: string;
  frappe_version?: string;
  readable_doctypes?: string[];
  writable_doctypes?: string[];
}

export type ToolMode = 'read_only' | 'read_write';

export async function addRemoteSite(url: string, siteName?: string): Promise<RemoteSite> {
  const res = await call.post(`${BASE}.add_remote_site`, { url, site_name: siteName || undefined });
  return res.message as RemoteSite;
}

export async function saveCredential(
  site: string,
  label: string,
  key: string,
  secret: string,
  replace = false,
): Promise<RemoteCredential> {
  const res = await call.post(`${BASE}.save_credential`, { site, label, key, secret, replace: replace ? 1 : 0 });
  return res.message as RemoteCredential;
}

export async function listRemoteSites(): Promise<RemoteSiteRow[]> {
  const res = await call.get(`${BASE}.list_remote_sites`);
  return (res.message as RemoteSiteRow[]) ?? [];
}

export async function recheckCredential(credential: string): Promise<RemoteCredential & { probe: ProbeResult }> {
  const res = await call.post(`${BASE}.recheck`, { credential });
  return res.message as RemoteCredential & { probe: ProbeResult };
}

export interface RevokeResult {
  credential: string;
  revoked: 0 | 1;
  unbound_agents: string[];
  /** Agents the server could not disconnect: they still point at this (now dead) key. */
  unbind_failed: string[];
}

export async function revokeCredential(credential: string): Promise<RevokeResult> {
  const res = await call.post(`${BASE}.revoke_credential`, { credential });
  const m = (res.message ?? {}) as Partial<RevokeResult>;
  return { credential, revoked: 1, unbound_agents: m.unbound_agents ?? [], unbind_failed: m.unbind_failed ?? [] };
}

export async function removeRemoteSite(site: string): Promise<void> {
  await call.post(`${BASE}.remove_remote_site`, { site });
}

export async function unbindAgent(agent: string, credential: string): Promise<void> {
  await call.post(`${BASE}.unbind_agent`, { agent, credential });
}

export async function getAgentRemoteSites(agent: string): Promise<AgentRemoteSite[]> {
  const res = await call.get(`${BASE}.get_agent_remote_sites`, { agent });
  return (res.message as AgentRemoteSite[]) ?? [];
}

/** Acknowledgement text for the code-reports toggle; empty string if the server cannot supply it. */
export async function getCodeReportsNotice(): Promise<string> {
  const res = await call.get(`${BASE}.get_code_reports_notice`);
  return ((res.message as { text?: string } | undefined)?.text) || '';
}

export async function probeCredential(credential: string): Promise<ProbeResult> {
  const res = await call.post(`${BASE}.probe`, { credential });
  return res.message as ProbeResult;
}

export async function bindAgentToCredential(args: {
  agent: string;
  credential: string;
  toolMode: ToolMode;
  requireWriteApproval: boolean;
  allowedDoctypes?: string;
  allowCodeReports?: boolean;
  codeReportsAck?: boolean;
}): Promise<void> {
  await call.post(`${BASE}.bind_agent`, {
    agent: args.agent,
    credential: args.credential,
    tool_mode: args.toolMode,
    require_write_approval: args.requireWriteApproval ? 1 : 0,
    allowed_doctypes: args.allowedDoctypes ?? '',
    allow_code_reports: args.allowCodeReports ? 1 : 0,
    code_reports_ack: args.allowCodeReports && args.codeReportsAck ? 1 : 0,
  });
}
