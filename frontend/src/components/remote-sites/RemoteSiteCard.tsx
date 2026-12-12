import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { getAgentRemoteSites, unbindAgent, type AgentRemoteSite } from '@/services/remote-sites/remoteSitesApi';

/** One clean summary sentence pair for the compact Setup line. */
export function compactSummary(r: AgentRemoteSite): string {
  const writes = r.tool_mode === 'read_write';
  const access = writes ? 'Can read and change records.' : 'Can only read records.';
  const approval = writes ? (r.require_write_approval ? ' Asks for your approval first.' : ' Changes run without asking.') : '';
  const who = `${r.site_name} as ${r.remote_user || 'the key user'}.`;
  const problem = r.revoked ? 'This key was revoked.' : r.error_code ? r.friendly_message || 'This key needs attention.' : '';
  return [who, problem || access + approval].join(' ');
}

/** Read-only summary of the remote Frappe sites this agent uses. Hidden when the agent has none. */
export function RemoteSiteCard({ agentId, compact = false }: { agentId?: string; compact?: boolean }) {
  const [rows, setRows] = useState<AgentRemoteSite[]>([]);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!agentId) return;
    try {
      setRows(await getAgentRemoteSites(agentId));
    } catch {
      setRows([]);
    }
  }, [agentId]);

  useEffect(() => {
    void load();
  }, [load]);

  const remove = async (row: AgentRemoteSite) => {
    setError(null);
    try {
      await unbindAgent(row.agent, row.credential);
      setConfirming(null);
      await load();
    } catch (e) {
      setError(getFrappeErrorMessage(e));
    }
  };

  if (!rows.length) return null;
  if (compact) {
    return (
      <section className="mt-5 space-y-2" aria-label="Remote site summary">
        {rows.map((r) => {
          return (
            <p key={r.credential} className="rounded-lg border p-3 text-sm">
              {compactSummary(r)}{' '}
              <Link className="underline" to="/mcp/remote-sites">Manage remote sites</Link>
            </p>
          );
        })}
      </section>
    );
  }
  return (
    <section className="mt-6 space-y-3" aria-label="Remote site">
      <h3 className="text-base font-medium">Remote site</h3>
      {rows.map((r) => {
        const writes = r.tool_mode === 'read_write';
        return (
          <div key={r.credential} className="space-y-2 rounded-lg border p-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <strong>{r.site_name}</strong>
              <Badge variant={writes ? 'pill-warning' : 'pill-neutral'}>{writes ? 'Read and write' : 'Read only'}</Badge>
              {r.revoked ? <Badge variant="pill-danger">Key revoked</Badge> : null}
            </div>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
              <dt className="text-steel">Acts as</dt>
              <dd>{r.remote_user || 'the key user'}</dd>
              <dt className="text-steel">Access level</dt>
              <dd>{r.error_code && !r.revoked ? 'Needs attention' : r.tier_label || r.tier || 'Not checked yet'}</dd>
              <dt className="text-steel">Approval</dt>
              <dd>{writes ? (r.require_write_approval ? 'On: you approve every change' : 'Off: changes run without asking') : 'Not needed (read only)'}</dd>
            </dl>
            {error && <p role="alert" className="text-destructive">{error}</p>}
            <div className="flex flex-wrap items-center gap-3">
              <Link className="underline" to="/mcp/remote-sites">Manage remote sites</Link>
              {r.can_manage ? (
                confirming === r.credential ? (
                  <span className="flex flex-wrap items-center gap-2">
                    <span>Stop this agent using {r.site_name}?</span>
                    <Button size="sm" variant="destructive" onClick={() => void remove(r)}>Yes, disconnect</Button>
                    <Button size="sm" variant="outline" onClick={() => setConfirming(null)}>Cancel</Button>
                  </span>
                ) : (
                  <Button size="sm" variant="outline" onClick={() => setConfirming(r.credential)}>Disconnect agent</Button>
                )
              ) : null}
            </div>
          </div>
        );
      })}
    </section>
  );
}
