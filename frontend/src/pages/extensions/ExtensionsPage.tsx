import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { PageFrame } from '@/layouts/PageFrame';
import {
  approveCapabilities,
  getCatalogue,
  getInstalledPlugins,
  installFromCatalogue,
  uninstallExtension,
  type CatalogueEntry,
  type CatalogueResponse,
  type InstalledPlugin,
} from '@/services/extensions/extensionsApi';

export { ExtensionsPage };
export default ExtensionsPage;

/** Why an entry cannot be installed right now, or null when it can. */
export function blockedReason(e: CatalogueEntry, installsEnabled: boolean): string | null {
  if (e.revoked) return 'Withdrawn by the publisher';
  if (!e.installable) return 'Not installable from here';
  if (!e.compatible) return 'Needs a different version of Huf';
  if (!installsEnabled) return 'Installing extensions is turned off on this site';
  return null;
}

function statusVariant(status: string) {
  if (status === 'Installed') return 'default' as const;
  if (status === 'Error') return 'destructive' as const;
  return 'secondary' as const;
}

function ExtensionsPage() {
  const [catalogue, setCatalogue] = useState<CatalogueResponse | null>(null);
  const [installed, setInstalled] = useState<InstalledPlugin[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (refresh = false) => {
    try {
      const [cat, inst] = await Promise.all([getCatalogue(refresh), getInstalledPlugins()]);
      setCatalogue(cat);
      setInstalled(inst);
      setError(null);
    } catch {
      setError('Could not load extensions.');
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const run = async (id: string, action: () => Promise<unknown>, done: string) => {
    setBusy(id);
    try {
      await action();
      toast.success(done);
      await load(true);
    } catch {
      /* the service already reported the reason */
    } finally {
      setBusy(null);
    }
  };

  const install = (e: CatalogueEntry) => {
    const origins = e.capabilities_required?.network_origins ?? [];
    const unsigned = !e.signature && !e.publisher;
    const note = (origins.length ? ` It will ask to contact: ${origins.join(', ')}.` : '') + (unsigned ? ' This extension is not signed by a trusted publisher.' : '');
    if (!window.confirm(`Install ${e.id} ${e.version}?${note}`)) return;
    void run(e.id, () => installFromCatalogue(e.id, unsigned), `${e.id} installed`);
  };

  return (
    <PageFrame
      title="Extensions"
      meta={`${installed.length} installed`}
      actions={<Button variant="outline" size="sm" onClick={() => void load(true)} data-testid="extensions-refresh">Refresh</Button>}
    >
      <div className="space-y-8 p-6 max-w-4xl mx-auto">
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}

        <section data-testid="extensions-installed">
          <h2 className="text-base font-semibold mb-2">Installed</h2>
          {installed.length === 0 ? (
            <p className="text-sm text-muted-foreground">Nothing installed yet.</p>
          ) : (
            <ul className="divide-y rounded-md border">
              {installed.map((p) => (
                <li key={p.name} className="flex items-center gap-3 p-3" data-testid={`installed-${p.name}`}>
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-medium">{p.name}</div>
                    <div className="text-xs text-muted-foreground">v{p.version} · {p.plugin_type.replace('_', ' ')}</div>
                  </div>
                  <Badge variant={statusVariant(p.status)}>{p.status}</Badge>
                  {p.status === 'Pending Approval' && (
                    <Button size="sm" disabled={busy === p.name} onClick={() => void run(p.name, () => approveCapabilities(p.name), 'Access approved')}>
                      Approve access
                    </Button>
                  )}
                  {p.plugin_type === 'integration_package' && (
                    <Button size="sm" variant="ghost" disabled={busy === p.name} onClick={() => void run(p.name, () => uninstallExtension(p.name), 'Removed')}>
                      Remove
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>

        <section data-testid="extensions-catalogue">
          <h2 className="text-base font-semibold mb-2">{catalogue?.name || 'Available extensions'}</h2>
          {catalogue && !catalogue.configured && (
            <p className="text-sm text-muted-foreground">No extension catalogue has been set up for this site.</p>
          )}
          {catalogue?.configured && catalogue.plugins.length === 0 && (
            <p className="text-sm text-muted-foreground">The catalogue is empty.</p>
          )}
          <ul className="space-y-2">
            {catalogue?.plugins.map((e) => {
              const reason = blockedReason(e, catalogue.installs_enabled);
              return (
                <li key={e.id} className="flex items-center gap-3 rounded-md border p-3" data-testid={`catalogue-${e.id}`}>
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-medium">{e.id} <span className="text-xs text-muted-foreground">v{e.version}</span></div>
                    {e.summary && <div className="text-sm text-muted-foreground">{e.summary}</div>}
                    {reason && <div className="text-xs text-muted-foreground" data-testid={`reason-${e.id}`}>{reason}</div>}
                  </div>
                  {e.revoked && <Badge variant="destructive">Withdrawn</Badge>}
                  {!e.compatible && !e.revoked && <Badge variant="secondary">Incompatible</Badge>}
                  {e.installed_version ? (
                    <Badge>Installed v{e.installed_version}</Badge>
                  ) : (
                    <Button size="sm" disabled={!!reason || busy === e.id} onClick={() => install(e)}>Install</Button>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      </div>
    </PageFrame>
  );
}
