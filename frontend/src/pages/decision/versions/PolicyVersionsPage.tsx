import { useCallback, useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { History, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { PageFrame } from '@/layouts/PageFrame';
import { Button } from '@/components/ui/button';
import { useDecisionCapabilities } from '@/components/decision/capabilities/useDecisionCapabilities';
import { DecisionEmptyState } from '@/components/decision/DecisionEmptyState';
import { RuntimeDisabledBanner } from '@/components/decision/RuntimeDisabledBanner';
import { PickSelect } from '@/components/decision/policy/PickSelect';
import { ConfirmActionDialog } from '@/components/decision/policy/ConfirmActionDialog';
import { useSiteTimezone } from '@/lib/serverTime';
import { formatVersion, relativeTime } from '@/components/decision/policy/versionFormat';
import { ToneDot } from '@/components/patterns/tones';
import {
  diffPolicyVersions,
  listPolicyVersions,
  setActiveVersion,
  type PolicyVersionChange,
  type PolicyVersionInfo,
} from '@/services/decision/decisionApi';

const show = (v: unknown) => (v === undefined || v === null ? 'none' : typeof v === 'string' ? v : JSON.stringify(v));

/** Versions of one policy: compare, pin the active version, roll back. */
export default function PolicyVersionsPage() {
  const { name = '' } = useParams<{ name: string }>();
  const navigate = useNavigate();
  useSiteTimezone(); // naive server times are read in the site zone, not the browser's
  const { canAdmin: canPin } = useDecisionCapabilities();
  const [versions, setVersions] = useState<PolicyVersionInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [a, setA] = useState('');
  const [b, setB] = useState('draft');
  const [pending, setPending] = useState<PolicyVersionInfo | null>(null);
  const [changes, setChanges] = useState<PolicyVersionChange[] | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listPolicyVersions(name);
      setVersions(data.versions);
      setA((prev) => prev || data.versions[0]?.name || '');
    } catch {
      setVersions([]);
    } finally {
      setLoading(false);
    }
  }, [name]);

  useEffect(() => {
    void load();
  }, [load]);

  const compare = async () => {
    if (!a) return;
    setBusy(true);
    try {
      setChanges(await diffPolicyVersions(name, a, b));
    } catch {
      setChanges(null);
    } finally {
      setBusy(false);
    }
  };

  const pin = async (v: PolicyVersionInfo) => {
    setPending(null);
    setBusy(true);
    try {
      await setActiveVersion(name, v.name);
      toast.success(`${formatVersion(v.version)} is now active`);
      await load();
    } catch {
      /* surfaced by the API client */
    } finally {
      setBusy(false);
    }
  };

  const active = versions.find((v) => v.is_active);
  const options = [{ value: 'draft', label: 'Current draft' }, ...versions.map((v) => ({ value: v.name, label: formatVersion(v.version) }))];

  return (
    <PageFrame
      title="Policy versions"
      meta={<span className="font-mono">{name}</span>}
      actions={
        <div className="flex gap-2">
          <Button variant="outline" size="sm" onClick={() => navigate(`/decision-policies/${encodeURIComponent(name)}`)}>
            Back to policy
          </Button>
          <Button variant="outline" size="sm" onClick={() => navigate(`/decision-policies/${encodeURIComponent(name)}/replay`)}>
            Replay
          </Button>
        </div>
      }
    >
      <ConfirmActionDialog
        open={pending !== null}
        onOpenChange={(open) => !open && setPending(null)}
        title={pending && active && pending.version < active.version ? `Roll back to ${formatVersion(pending.version)}?` : `Make ${pending ? formatVersion(pending.version) : ''} active?`}
        description={
          pending
            ? `${formatVersion(pending.version)} starts serving new calls${active ? ` and ${formatVersion(active.version)} stops` : ''}. The draft is not changed.`
            : ''
        }
        confirmLabel={pending && active && pending.version < active.version ? 'Roll back' : 'Make active'}
        onConfirm={() => pending && void pin(pending)}
      />
      <RuntimeDisabledBanner />
      {loading ? (
        <div className="flex justify-center py-12">
          <Loader2 className="h-6 w-6 animate-spin text-steel-soft" />
        </div>
      ) : versions.length === 0 ? (
        <DecisionEmptyState
          icon={History}
          title="No published versions"
          description="Publish the policy to create its first version."
          action={{ label: 'Open policy', onClick: () => navigate(`/decision-policies/${encodeURIComponent(name)}`) }}
        />
      ) : (
        <div className="space-y-6">
          <ul className="divide-y divide-line rounded border border-line">
            {versions.map((v) => (
              <li key={v.name} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                <div className="min-w-0">
                  <p className="text-ink">
                    {formatVersion(v.version)}
                    {v.is_active && <span className="ml-2 pill pill-live">Active</span>}
                  </p>
                  <p className="text-xs text-steel">
                    <ToneDot tone={v.status === 'Published' ? 'ready' : 'off'} className="mr-1.5" />
                    {v.status}
                    {v.published_on ? <> · <time title={relativeTime(v.published_on).title}>{relativeTime(v.published_on).text}</time></> : null}
                    {v.published_by ? ` · ${v.published_by}` : ''}
                  </p>
                </div>
                {canPin && !v.is_active && (
                  <Button size="sm" variant="outline" disabled={busy} onClick={() => setPending(v)}>
                    {active && v.version < active.version ? 'Roll back to this' : 'Make active'}
                  </Button>
                )}
              </li>
            ))}
          </ul>

          <section aria-label="Compare versions" className="space-y-3">
            <h2 className="text-body-text font-medium text-ink">Compare</h2>
            <div className="flex flex-wrap items-center gap-2">
              <PickSelect label="From version" value={a} onChange={setA} options={versions.map((v) => ({ value: v.name, label: formatVersion(v.version) }))} />
              <span className="text-steel">to</span>
              <PickSelect label="To version" value={b} onChange={setB} options={options} />
              <Button size="sm" onClick={compare} disabled={busy || !a}>Compare</Button>
            </div>
            {changes && (changes.length === 0 ? (
              <p className="text-sm text-steel">No differences.</p>
            ) : (
              <div className="overflow-x-auto rounded border border-line">
                <table className="w-full text-sm">
                  <thead className="text-left text-steel">
                    <tr><th className="px-3 py-2">Field</th><th className="px-3 py-2">Before</th><th className="px-3 py-2">After</th></tr>
                  </thead>
                  <tbody>
                    {changes.map((c) => (
                      <tr key={c.path} className="border-t border-line align-top">
                        <td className="px-3 py-2 font-mono">{c.path}</td>
                        <td className="px-3 py-2 font-mono text-steel">{show(c.before)}</td>
                        <td className="px-3 py-2 font-mono text-ink">{show(c.after)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
          </section>
        </div>
      )}
    </PageFrame>
  );
}
