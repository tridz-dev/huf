import { CheckCircle2, CircleDashed, XCircle } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { probeCredential, type ProbeResult, type RemoteCredential, type RemoteSite, type RemoteTier } from '@/services/remote-sites/remoteSitesApi';
import { ErrorBox, NextStepError, errorNext } from './wizardErrors';

/** Plain text per tier; "builder" is never usable by an agent. */
const TIER_TEXT: Record<Exclude<RemoteTier, ''>, { label: string; text: string }> = {
  'read-only': { label: 'Read only', text: 'Agents can look at data but cannot change anything.' },
  data: { label: 'Data', text: 'Agents can read and change the documents this user is allowed to.' },
  designer: {
    label: 'Designer',
    text: 'Agents can also build reports, dashboards and pages, but not change the structure of your site.',
  },
  builder: { label: 'Builder (blocked)', text: 'This key can change your site structure or permissions.' },
};

const CHECKS = ['Found your site', 'MCP is on', 'Key and secret accepted', 'Can read your data'];

function DoctypeList({ label, items }: { label: string; items?: string[] }) {
  if (!items) return null;
  return (
    <li>
      <strong>{label}:</strong> {items.length ? items.join(', ') : 'none'}
    </li>
  );
}

/** The save result already holds a full check; null when it does not (so the step asks the site). */
export function probeFromSaved(c: RemoteCredential): ProbeResult | null {
  if (c.stored !== 1 || !c.tier || c.error_code) return null;
  return {
    tier: c.tier,
    tier_label: c.tier_label,
    bindable: c.bindable,
    error_code: c.error_code,
    friendly_message: c.friendly_message,
    remote_user: c.remote_user,
    remote_roles: c.remote_roles,
    reasons: c.reasons ?? [],
    readable_doctypes: c.readable_doctypes,
    writable_doctypes: c.writable_doctypes,
  };
}

export function ResultStep({
  site,
  credential,
  instant = false,
  goTo,
  onBack,
  onContinue,
}: {
  site: RemoteSite;
  credential: RemoteCredential;
  /** Replace-key flow: the save call already returned the result, so show it at once. */
  instant?: boolean;
  goTo: (step: number) => void;
  onBack: () => void;
  onContinue: (probe: ProbeResult) => void;
}) {
  // Save just checked this key: reuse that result instead of asking the site again.
  const [probe, setProbe] = useState<ProbeResult | null>(() => probeFromSaved(credential));
  const [error, setError] = useState<string | null>(null);
  const [shownStep, setShown] = useState(0);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (attempt === 0 && probeFromSaved(credential)) return;
    let live = true;
    setError(null);
    probeCredential(credential.name)
      .then((r) => live && setProbe(r))
      .catch((e) => live && setError(getFrappeErrorMessage(e)));
    return () => {
      live = false;
    };
  }, [credential, attempt]);

  // Reveal the checklist one line at a time once the result is in (no streaming; the result is already complete).
  const total = probe && !(probe.error_code && !probe.tier) ? CHECKS.length : 0;
  const shown = instant ? total : shownStep;
  useEffect(() => {
    if (!probe || shown >= total) return;
    const t = setTimeout(() => setShown((n) => n + 1), 250);
    return () => clearTimeout(t);
  }, [probe, shown, total]);

  const failed = !!probe && !!probe.error_code && !probe.tier;
  const info = probe?.tier ? TIER_TEXT[probe.tier] : null;
  const finished = !!probe && (failed || shown >= total);
  const writes = probe?.writable_doctypes ?? [];

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-medium">Testing your site</h2>
      <ul className="space-y-1 text-sm" aria-label="Checks" aria-live="polite">
        {CHECKS.map((t, i) => {
          const failAt = failed && probe ? errorNext(probe.error_code).failedCheck : -1;
          const ok = failed ? i < failAt : i < shown;
          const bad = i === failAt;
          const skipped = failed && i > failAt;
          return (
            <li key={t} className={`flex items-center gap-2 ${ok ? '' : bad ? 'font-medium text-destructive' : 'text-steel'}`}>
              {bad ? (
                <XCircle className="size-4 shrink-0" aria-hidden="true" />
              ) : ok ? (
                <CheckCircle2 className="size-4 shrink-0 text-green-600" aria-hidden="true" />
              ) : (
                <CircleDashed className="size-4 shrink-0" aria-hidden="true" />
              )}
              <span>
                {t}: {bad ? 'failed' : skipped ? 'not checked' : ok ? 'passed' : 'waiting'}
              </span>
            </li>
          );
        })}
      </ul>
      {error && (
        <ErrorBox title="The check did not pass">
          {error}{' '}
          <button type="button" className="underline" onClick={() => setAttempt((n) => n + 1)}>Try the check again</button>
        </ErrorBox>
      )}
      {failed && probe && (
        <NextStepError title="The check did not pass" text={probe.friendly_message} code={probe.error_code} goTo={goTo} />
      )}
      {finished && probe && !failed && (
        <>
          {!probe.bindable && (
            <Alert variant="warning">
              <AlertTitle>Choose a limited key for agents</AlertTitle>
              <AlertDescription>
                {probe.friendly_message}
                {probe.reasons.length > 0 && (
                  <ul className="mt-2 list-disc pl-5">
                    {probe.reasons.map((r) => (
                      <li key={r}>{r}</li>
                    ))}
                  </ul>
                )}
              </AlertDescription>
            </Alert>
          )}
          <div className="space-y-2 rounded-lg border p-3 text-sm">
            <p>
              Connected to <strong>{site.site_name}</strong>
              {probe.frappe_version ? ` (Frappe ${probe.frappe_version})` : ''}. Huf will act as:
            </p>
            <ul className="list-disc space-y-1 pl-5">
              <li>
                <strong>User:</strong> {probe.remote_user || 'the key user'}
                {probe.user_full_name ? ` (${probe.user_full_name})` : ''}
              </li>
              <li><strong>Roles:</strong> {probe.remote_roles?.length ? probe.remote_roles.join(', ') : 'Your site does not share them with this key. That is fine.'}</li>
              <DoctypeList label="This key can read" items={probe.readable_doctypes} />
              <DoctypeList label="Can write" items={probe.writable_doctypes} />
            </ul>
            {info && (
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <Badge variant={probe.bindable ? 'pill-success' : 'pill-danger'}>{info.label}</Badge>
                <span>{info.text}</span>
              </div>
            )}
          </div>
          {probe.bindable && writes.length > 0 && (
            <Alert variant="warning">
              <AlertDescription>
                Agents using this key will ask you to approve every change. You can turn this off later.
              </AlertDescription>
            </Alert>
          )}
        </>
      )}
      <div className="flex gap-3">
        <Button variant="outline" onClick={onBack}>{probe?.bindable ? 'Back' : 'Use a different key'}</Button>
        {finished && probe?.bindable && (
          <Button onClick={() => onContinue(probe)}>Continue to agents</Button>
        )}
      </div>
    </div>
  );
}
