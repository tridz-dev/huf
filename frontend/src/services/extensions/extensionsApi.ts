import { db, call } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import { handleFrappeError } from '@/lib/frappe-error';

export interface CatalogueEntry {
  id: string;
  type: string;
  version: string;
  summary?: string;
  publisher?: string;
  signature?: string;
  revoked: boolean;
  compatible: boolean;
  installable: boolean;
  installed_version: string | null;
  installed_status: string | null;
  capabilities_required?: { network_origins?: string[] };
}

export interface CatalogueResponse {
  configured: boolean;
  name?: string;
  plugins: CatalogueEntry[];
  install_mode: string;
  installs_enabled: boolean;
}

export interface InstalledPlugin {
  name: string;
  plugin_type: string;
  version: string;
  status: string;
  source: string;
  trust_level?: string;
}

const M = 'huf.ai.plugins';

export async function getCatalogue(refresh = false): Promise<CatalogueResponse> {
  try {
    const r = await call.post(`${M}.catalogue.get_catalogue`, { refresh: refresh ? 1 : 0 });
    return r.message as CatalogueResponse;
  } catch (e) {
    return handleFrappeError(e, 'Load extensions catalogue');
  }
}

export async function getInstalledPlugins(): Promise<InstalledPlugin[]> {
  try {
    return (await db.getDocList(doctype['HUF Plugin'], {
      fields: ['name', 'plugin_type', 'version', 'status', 'source', 'trust_level'],
      orderBy: { field: 'modified', order: 'desc' },
      limit: 200,
    })) as InstalledPlugin[];
  } catch (e) {
    return handleFrappeError(e, 'Load installed extensions');
  }
}

async function post(method: string, args: Record<string, unknown>) {
  try {
    return (await call.post(method, args)).message;
  } catch (e) {
    return handleFrappeError(e, 'Extension action');
  }
}

export const installFromCatalogue = (pluginId: string, approveUnsigned = false) =>
  post(`${M}.catalogue.install_from_catalogue`, { plugin_id: pluginId, approve_unsigned: approveUnsigned ? 1 : 0 });
export const approveCapabilities = (pluginId: string) => post(`${M}.lifecycle.approve_plugin_capabilities`, { plugin_id: pluginId });
export const uninstallExtension = (pluginId: string) => post(`${M}.integration_package.uninstall_integration_package`, { plugin_id: pluginId });
