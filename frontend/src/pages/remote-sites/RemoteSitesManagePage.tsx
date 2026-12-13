import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { PageFrame } from '@/layouts/PageFrame';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { linkRoutes } from '@/lib/link-routes';
import {
  listRemoteSites,
  recheckCredential,
  removeRemoteSite,
  revokeCredential,
  unbindAgent,
  type RemoteCredential,
  type RemoteSiteRow,
} from '@/services/remote-sites/remoteSitesApi';

const TIER_LABEL: Record<string, string> = { 'read-only': 'Read only', data: 'Data', designer: 'Designer', builder: 'Builder (blocked)' };

/** A site is fine when it has at least one usable key and no stored error. */
function siteOk(site: RemoteSiteRow): boolean {
  return site.status !== 'Error' && site.credentials.some((c) => !c.revoked && !c.error_code);
}

/** The key row already says "Needs attention" when it is the site's only key, so the site badge would repeat it. */
/** A site can be removed only when none of its keys is live (no keys, or all revoked). */
export function canRemoveSite(site: RemoteSiteRow): boolean {
  return site.credentials.every((c) => !!c.revoked);
}

function RemoveSite({ site, onChanged }: { site: RemoteSiteRow; onChanged: () => void }) {
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const remove = async () => {
    setBusy(true);
    setMessage(null);
    try {
      await removeRemoteSite(site.name);
      onChanged();
    } catch (e) {
      setMessage(getFrappeErrorMessage(e));
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      {confirm ? (
        <>
          <span>Remove this site and its revoked keys?</span>
          <Button size="sm" variant="destructive" disabled={busy} onClick={() => void remove()}>Yes, remove</Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => setConfirm(false)}>Cancel</Button>
        </>
      ) : (
        <Button size="sm" variant="destructive-ghost" onClick={() => setConfirm(true)}>Remove site</Button>
      )}
      {message && <p role="alert" className="text-destructive">{message}</p>}
    </div>
  );
}

/** "Checked 5 minutes ago". The server time has no zone, so it is read as UTC; anything odd falls back to the raw text. */
export function lastCheckedText(probedAt: string | undefined, now: number = Date.now()): string {
  if (!probedAt) return 'Not checked yet';
  const t = Date.parse(`${probedAt.trim().replace(' ', 'T')}Z`);
  if (Number.isNaN(t)) return `Last checked ${probedAt}`;
  const mins = Math.floor((now - t) / 60000);
  if (mins < -5) return `Last checked ${probedAt}`;
  if (mins < 1) return 'Checked just now';
  if (mins < 60) return `Checked ${mins} minute${mins === 1 ? '' : 's'} ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `Checked ${hours} hour${hours === 1 ? '' : 's'} ago`;
  const days = Math.floor(hours / 24);
  return `Checked ${days} day${days === 1 ? '' : 's'} ago`;
}

/** Confirmation text before a revoke, naming the agents that lose the key. */
export function revokeConfirmText(agentNames: string[]): string {
  const who = agentNames.length ? ` and disconnects these agents: ${agentNames.join(', ')}` : '';
  return `Revoke this key? Huf deletes it${who}. The key still works on your site until you generate new keys there.`;
}

/** Error text for agents a revoke could not disconnect. */
export function unbindFailedText(agentNames: string[]): string {
  return `The key is revoked, but these agents could not be disconnected: ${agentNames.join(', ')}. Disconnect them yourself so they stop pointing at it.`;
}

export function siteBadgeRedundant(site: RemoteSiteRow): boolean {
  const only = site.credentials.length === 1 ? site.credentials[0] : null;
  return !!only && !only.revoked && !!only.error_code && !siteOk(site);
}

function CredentialRow({ site, cred, onChanged }: { site: RemoteSiteRow; cred: RemoteCredential; onChanged: () => void }) {
  const [busyAction, setBusyAction] = useState<'check' | 'revoke' | 'disconnect' | null>(null);
  const busy = busyAction !== null;
  const [confirmRevoke, setConfirmRevoke] = useState(false);
  const [confirmUnbind, setConfirmUnbind] = useState<string | null>(null);
  const [message, setMessageText] = useState<string | null>(null);
  const [messageIsError, setMessageIsError] = useState(false);
  const setMessage = (text: string | null, isError = true) => {
    setMessageText(text);
    setMessageIsError(isError);
  };

  const run = async (action: 'check' | 'revoke' | 'disconnect', fn: () => Promise<void>) => {
    setBusyAction(action);
    setMessage(null);
    try {
      await fn();
      onChanged();
    } catch (e) {
      setMessage(getFrappeErrorMessage(e));
    } finally {
      setBusyAction(null);
    }
  };

  const recheck = () =>
    run('check', async () => {
      const r = await recheckCredential(cred.name);
      setMessage(r.error_code ? r.friendly_message : 'Checked just now. This key works.', !!r.error_code);
    });

  return (
    <li className="space-y-2 rounded-lg border p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <strong>{cred.remote_user || cred.label}</strong>
        <span className="text-steel">({cred.label})</span>
        {cred.revoked ? (
          <Badge variant="pill-neutral">Revoked</Badge>
        ) : cred.error_code ? (
          <Badge variant="pill-danger">Needs attention</Badge>
        ) : (
          <Badge variant="pill-success">{TIER_LABEL[cred.tier] ?? 'Connected'}</Badge>
        )}
      </div>
      <p className="text-steel" title={cred.probed_at ? `Last checked ${cred.probed_at}` : undefined}>{lastCheckedText(cred.probed_at)}</p>
      {cred.error_code && !cred.revoked && message !== cred.friendly_message && <p className="text-destructive">{cred.friendly_message}</p>}
      {message && <p role={messageIsError ? 'alert' : 'status'} className={messageIsError ? 'text-destructive' : undefined}>{message}</p>}
      <div>
        <strong>Agents using this key:</strong>
        {cred.agents?.length ? (
          <ul className="mt-1 space-y-1">
            {cred.agents.map((a) => (
              <li key={a.agent} className="flex flex-wrap items-center gap-2">
                <Link className="underline" to={linkRoutes.agent(a.agent)}>{a.agent_name}</Link>
                <span className="text-steel">{a.tool_mode === 'read_write' ? 'read and write' : 'read only'}</span>
                {confirmUnbind === a.agent ? (
                  <span className="flex flex-wrap items-center gap-2">
                    <span>Disconnect this agent? It loses this site's tools now.</span>
                    <Button size="sm" variant="destructive" disabled={busy} onClick={() => { setConfirmUnbind(null); void run('disconnect', () => unbindAgent(a.agent, cred.name)); }}>{busyAction === 'disconnect' ? 'Disconnecting...' : 'Yes, disconnect'}</Button>
                    <Button size="sm" variant="outline" onClick={() => setConfirmUnbind(null)}>Cancel</Button>
                  </span>
                ) : (
                  <Button size="sm" variant="outline" disabled={busy} onClick={() => setConfirmUnbind(a.agent)}>
                    {busyAction === 'disconnect' ? 'Disconnecting...' : 'Disconnect agent'}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <span> none</span>
        )}
      </div>
      {!cred.revoked && (
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="outline" disabled={busy} onClick={() => void recheck()}>
            {busyAction === 'check' ? 'Checking...' : 'Check again'}
          </Button>
          <Button asChild size="sm" variant="outline">
            <Link to={`/mcp/connect-site?site=${encodeURIComponent(site.name)}&replace=${encodeURIComponent(cred.label)}`}>Replace key</Link>
          </Button>
          {confirmRevoke ? (
            <span className="flex flex-wrap items-center gap-2">
              <span>{revokeConfirmText((cred.agents ?? []).map((a) => a.agent_name || a.agent))}</span>
              <Button size="sm" variant="destructive" disabled={busy} onClick={() => void run('revoke', async () => {
                const r = await revokeCredential(cred.name);
                if (r.unbind_failed.length) {
                  const names = r.unbind_failed.map((id) => cred.agents?.find((a) => a.agent === id)?.agent_name || id);
                  setMessage(unbindFailedText(names));
                }
              })}>{busyAction === 'revoke' ? 'Revoking...' : 'Yes, revoke'}</Button>
              <Button size="sm" variant="outline" onClick={() => setConfirmRevoke(false)}>Cancel</Button>
            </span>
          ) : (
            <Button size="sm" variant="destructive-ghost" disabled={busy} onClick={() => setConfirmRevoke(true)}>Revoke</Button>
          )}
        </div>
      )}
    </li>
  );
}

export default function RemoteSitesManagePage() {
  const [sites, setSites] = useState<RemoteSiteRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setSites(await listRemoteSites());
      setError(null);
    } catch (e) {
      setError(getFrappeErrorMessage(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <PageFrame title="Remote Frappe sites">
      <div className="mx-auto w-full max-w-2xl space-y-6 p-4">
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
        {sites === null && !error && <p className="text-sm text-steel">Loading...</p>}
        {sites?.length === 0 && (
          <p className="text-sm">
            No sites yet. <Link className="underline" to="/mcp/connect-site">Connect a Frappe site</Link>
          </p>
        )}
        {sites?.map((site) => (
          <section key={site.name} className="space-y-3" aria-label={site.site_name}>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-lg font-medium">{site.site_name}</h2>
              {site.credentials.length === 0 ? (
                <Badge variant="pill-neutral">No keys yet</Badge>
              ) : siteBadgeRedundant(site) ? null : (
                <Badge variant={siteOk(site) ? 'pill-success' : 'pill-danger'}>{siteOk(site) ? 'Connected' : 'Needs attention'}</Badge>
              )}
              <span className="break-all text-sm text-steel">{site.site_url}</span>
            </div>
            {site.credentials.length === 0 && (
              <p className="text-sm text-steel">No keys yet. Add a key to use this site with an agent.</p>
            )}
            <ul className="space-y-3">
              {site.credentials.map((c) => (
                <CredentialRow key={c.name} site={site} cred={c} onChanged={() => void load()} />
              ))}
            </ul>
            <Button asChild size="sm" variant="outline">
              <Link to={`/mcp/connect-site?site=${encodeURIComponent(site.name)}`}>Add another key</Link>
            </Button>
            {canRemoveSite(site) && <RemoveSite site={site} onChanged={() => void load()} />}
          </section>
        ))}
        {sites && sites.length > 0 && (
          <Button asChild variant="outline">
            <Link to="/mcp/connect-site">Connect another site</Link>
          </Button>
        )}
      </div>
    </PageFrame>
  );
}
