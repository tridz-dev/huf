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

export async function saveCredential(site: string, label: string, key: string, secret: string): Promise<RemoteCredential> {
  const res = await call.post(`${BASE}.save_credential`, { site, label, key, secret });
  return res.message as RemoteCredential;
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
