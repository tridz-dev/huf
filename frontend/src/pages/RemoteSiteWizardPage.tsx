import { CheckCircle2, CircleDashed, XCircle } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Switch } from '@/components/ui/switch';
import { PageFrame } from '@/layouts/PageFrame';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { getAvailableAgents } from '@/services/gatewayApi';
import {
  addRemoteSite,
  bindAgentToCredential,
  getCodeReportsNotice,
  listRemoteSites,
  probeCredential,
  saveCredential,
  type ProbeResult,
  type RemoteCredential,
  type RemoteSite,
  type RemoteTier,
  type ToolMode,
} from '@/services/remoteSitesApi';

const STEPS = ['Site address', 'Prepare your site', 'Key and secret', 'Test and check', 'Pick an agent'];

/** Used when the server does not send code_reports_ack_text. */
const FALLBACK_CODE_REPORTS_ACK =
  'I understand that Query and Script reports run code or database queries on your site and may show rows that this user\'s permissions would normally hide.';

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

type ErrorNext = { step: number | null; linkText: string; failedCheck: number };

/** Where each error code sends the user (step index, null = stay) and which checklist line failed. */
const ERROR_NEXT: Record<string, ErrorNext> = {
  unreachable: { step: 0, linkText: 'Change the site address', failedCheck: 0 },
  dns_error: { step: 0, linkText: 'Change the site address', failedCheck: 0 },
  ssrf_blocked: { step: 0, linkText: 'Change the site address', failedCheck: 0 },
  not_frappe: { step: 0, linkText: 'Change the site address', failedCheck: 0 },
  tls_error: { step: 0, linkText: 'Change the site address', failedCheck: 0 },
  timeout: { step: null, linkText: '', failedCheck: 0 },
  no_mcp_access: { step: 1, linkText: 'Back to step 2: prepare your site', failedCheck: 1 },
  mcp_disabled: { step: 1, linkText: 'Back to step 2: prepare your site', failedCheck: 1 },
  mcp_failed: { step: 1, linkText: 'Back to step 2: prepare your site', failedCheck: 1 },
  bad_key: { step: null, linkText: '', failedCheck: 2 },
  whoami_failed: { step: null, linkText: '', failedCheck: 2 },
  roles_failed: { step: 1, linkText: 'Back to step 2: prepare your site', failedCheck: 3 },
  builder: { step: 1, linkText: 'Create a limited user', failedCheck: 3 },
  builder_blocked: { step: 1, linkText: 'Create a limited user', failedCheck: 3 },
  unknown_adapter: { step: null, linkText: '', failedCheck: 3 },
  not_tested: { step: null, linkText: '', failedCheck: 3 },
  revoked: { step: null, linkText: '', failedCheck: 2 },
  label_exists: { step: null, linkText: '', failedCheck: 2 },
};
const DEFAULT_NEXT: ErrorNext = { step: null, linkText: '', failedCheck: 3 };
const errorNext = (code: string): ErrorNext => ERROR_NEXT[code] ?? DEFAULT_NEXT;

/** Every code the backend can send (huf/api/remote_sites.py FRIENDLY_MESSAGES plus unknown_adapter) must have a place here. */
export const HANDLED_ERROR_CODES = Object.keys(ERROR_NEXT);

const KEY_PROBLEM_CODES = ['bad_key', 'no_mcp_access', 'builder', 'builder_blocked', 'whoami_failed', 'revoked'];
/** Codes where re-typing the key and secret is the fix. */
const KEY_FIELD_CODES = ['bad_key', 'whoami_failed'];
const ADDRESS_PROBLEM_CODES = ['dns_error', 'unreachable', 'ssrf_blocked', 'tls_error', 'timeout', 'not_frappe'];

/** Banner title by error code: address problems must not blame the key. */
export function errorTitle(code: string): string {
  if (code === 'label_exists') return 'That name is already used';
  if (ADDRESS_PROBLEM_CODES.includes(code)) return 'We cannot reach this site';
  if (KEY_PROBLEM_CODES.includes(code)) return 'This key cannot be used';
  return 'The check did not pass';
}

/** Plain message for a failure plus the link to the step that fixes it. */
function NextStepError({ title, text, code, goTo }: { title: string; text: string; code: string; goTo: (step: number) => void }) {
  const next = errorNext(code);
  return (
    <ErrorBox title={title}>
      {text}
      {next.step !== null ? (
        <>
          {' '}
          <button type="button" className="underline" onClick={() => goTo(next.step as number)}>{next.linkText}</button>
        </>
      ) : (
        <> {KEY_FIELD_CODES.includes(code) ? 'Check the key and secret, then try again.' : code === 'timeout' ? 'Try again in a minute.' : 'The check did not pass. Try again.'}</>
      )}
    </ErrorBox>
  );
}

/**
 * Tidy what the user pasted: add https://, drop /app, /desk, /login and trailing slashes.
 * Returns the cleaned address or an error text (http is refused except on localhost).
 */
function normaliseSiteUrl(raw: string): { url: string; error?: string } {
  let v = raw.trim();
  if (!v) return { url: '' };
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(v)) v = `https://${v}`;
  let u: URL;
  try {
    u = new URL(v);
  } catch {
    return { url: '', error: 'That does not look like a web address.' };
  }
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(u.hostname);
  if (u.protocol === 'http:' && !local) {
    return { url: '', error: 'Use https:// so your key is not sent in the open.' };
  }
  if (u.protocol !== 'https:' && u.protocol !== 'http:') return { url: '', error: 'Use an address that starts with https://.' };
  return { url: u.origin };
}

export default function RemoteSiteWizardPage() {
  const [step, setStep] = useState(0);
  const [site, setSite] = useState<RemoteSite | null>(null);
  const [credential, setCredential] = useState<RemoteCredential | null>(null);
  const [remoteUser, setRemoteUser] = useState('');
  const bodyRef = useRef<HTMLDivElement>(null);
  const firstStep = useRef(true);
  const [presetError, setPresetError] = useState<string | null>(null);
  const [replaced, setReplaced] = useState<ReplacedKey | null>(null);
  const [params] = useSearchParams();
  const presetSite = params.get('site');
  const presetReplace = params.get('replace') || '';

  // Coming from the manage screen ("Add another key" / "Replace key"): skip straight to the key step.
  useEffect(() => {
    if (!presetSite) return;
    let live = true;
    setPresetError(null);
    void listRemoteSites().then((rows) => {
      const found = rows.find((r) => r.name === presetSite);
      if (live && !found) setPresetError('That site was not found. It may have been removed. Start from the site address below.');
      if (live && found) {
        setSite({ name: found.name, site_name: found.site_name, site_url: found.site_url });
        const old = presetReplace ? found.credentials.find((c) => c.label === presetReplace) : undefined;
        if (old) setReplaced({ label: old.label, remote_user: old.remote_user || '', agents: (old.agents ?? []).map((a) => a.agent_name || a.agent) });
        setStep(2);
      }
    }).catch((e) => {
      if (live) setPresetError(`We could not load that site: ${getFrappeErrorMessage(e)}. Start from the site address below, or reload.`);
    });
    return () => {
      live = false;
    };
  }, [presetSite, presetReplace]);

  // Move focus to the new step's heading so keyboard and screen-reader users land on it.
  useEffect(() => {
    if (firstStep.current) {
      firstStep.current = false;
      return;
    }
    const h2 = bodyRef.current?.querySelector('h2');
    if (h2) {
      h2.setAttribute('tabindex', '-1');
      h2.focus();
    }
  }, [step]);

  return (
    <PageFrame title="Connect a Frappe site">
      <div ref={bodyRef} className="mx-auto w-full max-w-xl space-y-6 p-4">
        <ol className="flex flex-wrap gap-2 text-sm" aria-label="Steps">
          {STEPS.map((title, i) => (
            <li key={title} aria-current={i === step ? 'step' : undefined}>
              <Badge variant={i === step ? 'pill-info' : 'pill-neutral'}>
                {i + 1}. {title}
                {i === step && <span> (current)</span>}
              </Badge>
            </li>
          ))}
        </ol>
        {presetError && step === 0 && <ErrorBox title="Could not open that site">{presetError}</ErrorBox>}
        {step === 0 && (
          <SiteStep
            onDone={(s) => {
              setSite(s);
              setStep(1);
            }}
          />
        )}
        {step === 1 && site && <PrepareStep site={site} onBack={() => setStep(0)} onDone={() => setStep(2)} />}
        {step === 2 && site && (
          <CredentialStep
            site={site}
            presetReplace={presetReplace}
            goTo={setStep}
            onBack={() => setStep(1)}
            onDone={(c) => {
              setCredential(c);
              setStep(3);
            }}
          />
        )}
        {step === 3 && site && credential && (
          <ResultStep
            site={site}
            credential={credential}
            instant={!!replaced && credential.label === replaced.label}
            goTo={setStep}
            onBack={() => setStep(2)}
            onContinue={(p) => {
              setRemoteUser(p.remote_user || credential.remote_user || '');
              setStep(4);
            }}
          />
        )}
        {step === 4 && credential && replaced && credential.label === replaced.label && (
          <ReplacedStep credential={credential} replaced={replaced} />
        )}
        {step === 4 && credential && !(replaced && credential.label === replaced.label) && <BindStep credential={credential} site={site} remoteUser={remoteUser} />}
      </div>
    </PageFrame>
  );
}

interface ReplacedKey {
  label: string;
  remote_user: string;
  agents: string[];
}

function ReplacedStep({ credential, replaced }: { credential: RemoteCredential; replaced: ReplacedKey }) {
  const navigate = useNavigate();
  const newUser = credential.remote_user || '';
  const userChanged = !!newUser && !!replaced.remote_user && newUser !== replaced.remote_user;
  return (
    <div className="space-y-4">
      <div role="status" className="flex items-start gap-3 rounded-lg border border-green-600/40 p-3">
        <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-green-600" aria-hidden="true" />
        <div className="space-y-1 text-sm">
          <h2 className="text-lg font-medium">Key replaced</h2>
          <p>
            {replaced.agents.length
              ? `Key replaced. These agents keep working: ${replaced.agents.join(', ')}.`
              : 'Key replaced. No agents use this key yet.'}
          </p>
        </div>
      </div>
      {userChanged && (
        <Alert variant="warning">
          <AlertTitle>The new key belongs to a different user</AlertTitle>
          <AlertDescription>
            The old key acted as {replaced.remote_user}. The new key acts as {newUser}, so these agents now see what {newUser} can see.
          </AlertDescription>
        </Alert>
      )}
      <Button variant="outline" onClick={() => navigate('/mcp/remote-sites')}>Manage remote sites</Button>
    </div>
  );
}

function ErrorBox({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <Alert variant="destructive">
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>{children}</AlertDescription>
    </Alert>
  );
}

function SiteStep({ onDone }: { onDone: (site: RemoteSite) => void }) {
  const [url, setUrl] = useState('');
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const norm = normaliseSiteUrl(url);

  const next = async () => {
    if (norm.error || !norm.url) return;
    setBusy(true);
    setError(null);
    try {
      onDone(await addRemoteSite(norm.url, name.trim()));
    } catch (e) {
      setError(getFrappeErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-medium">Which site do you want to connect?</h2>
      <div className="space-y-1.5">
        <Label htmlFor="rs-url">Site address</Label>
        <Input id="rs-url" value={url} placeholder="https://mycompany.erpnext.com" onChange={(e) => setUrl(e.target.value)} />
        <p className="text-sm text-steel">The web address you use to open your site, for example https://mycompany.erpnext.com</p>
        {norm.error && <p className="text-sm text-destructive">{norm.error}</p>}
        {norm.url && !norm.error && (
          <p className="text-sm">
            We will connect to: <strong className="break-all">{norm.url}</strong>
          </p>
        )}
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="rs-name">Friendly name (optional)</Label>
        <Input id="rs-name" value={name} onChange={(e) => setName(e.target.value)} />
        <p className="text-sm text-steel">Only for you, so you can tell sites apart.</p>
      </div>
      <p className="text-sm text-steel">We only save the address now. We check that your site answers on the last step.</p>
      {error && <ErrorBox title="We cannot use that address">{error}</ErrorBox>}
      <Button onClick={() => void next()} disabled={busy || !norm.url || !!norm.error}>
        {busy ? 'Saving the address...' : 'Continue'}
      </Button>
    </div>
  );
}

function PrepareStep({ site, onBack, onDone }: { site: RemoteSite; onBack: () => void; onDone: () => void }) {
  const [ticked, setTicked] = useState<boolean[]>([false, false, false]);
  const rows = [
    {
      title: 'Turn on MCP (lets Huf talk to your site).',
      text: 'Open System Settings, tick "Enable MCP", and save.',
      link: `${site.site_url}/app/system-settings`,
      linkText: 'Open System Settings',
    },
    {
      title: 'Pick or create a user for Huf.',
      text: 'Give this user only the roles it needs (for example Sales User). The user must also have the "Desk User" role. Whatever this user can do, the agent can do. Nothing more.',
      link: `${site.site_url}/app/user`,
      linkText: 'Open Users',
    },
    {
      title: 'Create an API key for that user.',
      text: 'Open the user, scroll to "API Access", click "Generate Keys". Copy the secret now, it is shown only once.',
      link: `${site.site_url}/app/user`,
      linkText: 'Open Users',
    },
  ];
  return (
    <div className="space-y-4">
      <h2 className="text-lg font-medium">Do these 3 things on your site (about 2 minutes)</h2>
      <ol className="space-y-3">
        {rows.map((r, i) => (
          <li key={r.title} className="flex gap-3 rounded-lg border p-3 text-sm">
            <Checkbox
              id={`rs-prep-${i}`}
              checked={ticked[i]}
              onCheckedChange={(v) => setTicked((t) => t.map((x, j) => (j === i ? v === true : x)))}
              aria-label={`Done: ${r.title}`}
              className="mt-0.5"
            />
            <div className="space-y-1">
              <p>
                <strong>{i + 1}. {r.title}</strong> {r.text}
              </p>
              <a className="underline" href={r.link} target="_blank" rel="noreferrer">{r.linkText}</a>
              <span className="text-steel"> (opens your site in a new tab)</span>
            </div>
          </li>
        ))}
      </ol>
      <p className="text-sm text-steel">The ticks are only reminders. We check everything on the last step.</p>
      <Alert variant="warning">
        <AlertDescription>Do not use the Administrator user or a user with System Manager. Create a normal user for the agent.</AlertDescription>
      </Alert>
      <div className="flex gap-3">
        <Button variant="outline" onClick={onBack}>Back</Button>
        <Button onClick={onDone}>I have done this</Button>
      </div>
    </div>
  );
}

/** Helpful default key name: the site host plus "key", numbered from the second key on. */
export function defaultKeyLabel(site: { site_url?: string; site_name?: string }, n: number): string {
  let host = site.site_name || '';
  try {
    host = new URL(site.site_url || '').hostname || host;
  } catch {
    /* keep site_name */
  }
  return `${host || 'site'} key${n > 1 ? ` ${n}` : ''}`;
}

function CredentialStep({
  site,
  presetReplace,
  goTo,
  onBack,
  onDone,
}: {
  site: RemoteSite;
  presetReplace: string;
  goTo: (step: number) => void;
  onBack: () => void;
  onDone: (credential: RemoteCredential) => void;
}) {
  const [key, setKey] = useState('');
  const [secret, setSecret] = useState('');
  const [label, setLabel] = useState(presetReplace);
  const [labelTouched, setLabelTouched] = useState(!!presetReplace);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<{ title: string; text: string; code: string } | null>(null);

  // Default label "<host> key" (plus a number when the site already has keys), so a second key never takes the first one's name.
  useEffect(() => {
    if (labelTouched) return;
    let live = true;
    void listRemoteSites()
      .then((rows) => {
        const n = (rows.find((r) => r.name === site.name)?.credentials.length ?? 0) + 1;
        if (live) setLabel(defaultKeyLabel(site, n));
      })
      .catch(() => live && setLabel(defaultKeyLabel(site, 1)));
    return () => {
      live = false;
    };
  }, [site.name, labelTouched]);

  const onKey = (value: string) => {
    // Pasting "key:secret" fills both fields.
    const parts = value.split(':');
    if (parts.length === 2 && parts[0] && parts[1]) {
      setKey(parts[0].trim());
      setSecret(parts[1].trim());
    } else setKey(value);
  };

  const check = async (replace = false) => {
    setBusy(true);
    setFailure(null);
    try {
      // The server checks the key first and stores nothing unless an agent may use it.
      const saved = await saveCredential(site.name, label.trim(), key.trim(), secret.trim(), replace || (!!presetReplace && label.trim() === presetReplace));
      if (saved.error_code || saved.stored === 0 || saved.tier === 'builder') {
        setFailure({
          title: errorTitle(saved.tier === 'builder' && !saved.error_code ? 'builder' : saved.error_code),
          text: saved.friendly_message || 'The site did not accept this key.',
          code: saved.error_code || 'unknown',
        });
      } else onDone(saved);
    } catch (e) {
      setFailure({ title: 'The check did not pass', text: getFrappeErrorMessage(e), code: 'unknown' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy && key.trim() && secret.trim() && label.trim()) void check();
      }}
    >
      <h2 className="text-lg font-medium">Paste the key and secret</h2>
      <div className="space-y-1.5">
        <Label htmlFor="rs-label">Key name</Label>
        <Input
          id="rs-label"
          value={label}
          autoComplete="off"
          onFocus={(e) => {
            // A suggested name is replaced when the user starts typing, never appended to.
            if (!labelTouched) e.currentTarget.select();
          }}
          onChange={(e) => {
            setLabel(e.target.value);
            setLabelTouched(true);
          }}
        />
        <p className="text-sm text-steel">
          This is only a name so you can recognise the key later. We suggest the site address; you can use the site user instead, for example sales_agent. Different agents can use different keys on the same site.
        </p>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="rs-key">API key</Label>
        <Input id="rs-key" value={key} onChange={(e) => onKey(e.target.value)} autoComplete="off" spellCheck={false} autoCapitalize="off" />
        <p className="text-sm text-steel">A short code from the user&apos;s &quot;API Access&quot; section.</p>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="rs-secret">API secret</Label>
        <Input id="rs-secret" type="password" autoComplete="new-password" spellCheck={false} value={secret} onChange={(e) => setSecret(e.target.value)} />
        <p className="text-sm text-steel">The long code shown once when you generated the keys.</p>
      </div>
      {failure && failure.code === 'label_exists' && (
        <ErrorBox title={failure.title}>
          {failure.text}{' '}
          <button type="button" className="underline" disabled={busy} onClick={() => void check(true)}>Replace key</button>
        </ErrorBox>
      )}
      {failure && failure.code !== 'label_exists' && (
        <NextStepError title={failure.title} text={failure.text} code={failure.code} goTo={goTo} />
      )}
      <div className="flex gap-3">
        <Button type="button" variant="outline" onClick={onBack} disabled={busy}>Back</Button>
        <Button type="submit" disabled={busy || !key.trim() || !secret.trim() || !label.trim()}>
          {busy ? 'Checking with your site...' : 'Save and check'}
        </Button>
      </div>
    </form>
  );
}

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

function ResultStep({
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

function BindStep({ credential, site, remoteUser }: { credential: RemoteCredential; site: RemoteSite | null; remoteUser: string }) {
  const navigate = useNavigate();
  const [agents, setAgents] = useState<{ name: string; agent_name: string }[] | null>(null);
  const [agent, setAgent] = useState('');
  const [toolMode, setToolMode] = useState<ToolMode>('read_only');
  const [approval, setApproval] = useState(true);
  const [allowCodeReports, setAllowCodeReports] = useState(false);
  const [codeAck, setCodeAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [ackText, setAckText] = useState('');
  const [agentsError, setAgentsError] = useState<string | null>(null);
  const [agentsTry, setAgentsTry] = useState(0);

  useEffect(() => {
    let live = true;
    setAgentsError(null);
    getAvailableAgents()
      .then((a) => live && setAgents(a))
      .catch((e) => {
        if (!live) return;
        setAgents([]);
        setAgentsError(getFrappeErrorMessage(e));
      });
    getCodeReportsNotice()
      .then((t) => live && setAckText(t))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [agentsTry]);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await bindAgentToCredential({ agent, credential: credential.name, toolMode, requireWriteApproval: approval, allowCodeReports, codeReportsAck: codeAck });
      setDone(true);
    } catch (e) {
      setError(getFrappeErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  if (done) {
    return (
      <div className="space-y-4">
        <div role="status" className="flex items-start gap-3 rounded-lg border border-green-600/40 p-3">
          <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-green-600" aria-hidden="true" />
          <div className="space-y-1 text-sm">
            <h2 className="text-lg font-medium">Connected</h2>
            <p>Site: <strong>{site?.site_name || credential.site}</strong></p>
            <p>Acting as: <strong>{remoteUser || credential.remote_user || credential.label}</strong></p>
            <p>Agent: <strong>{agents?.find((a) => a.name === agent)?.agent_name || agent}</strong></p>
            <p>Access: <strong>{toolMode === 'read_write' ? (approval ? 'Read and change, with your approval' : 'Read and change') : 'Read only'}</strong></p>
          </div>
        </div>
        <p className="text-sm">Try asking the agent: &quot;Show me my latest customers.&quot;</p>
        <div className="flex flex-wrap gap-3">
          <Button onClick={() => navigate(`/chat/new?agent=${encodeURIComponent(agent)}`)}>Chat with the agent</Button>
          <Button variant="outline" onClick={() => navigate('/mcp/remote-sites')}>Manage remote sites</Button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-medium">Which agent should use this site?</h2>
      <div className="space-y-1.5">
        <Label htmlFor="rs-agent">Agent</Label>
        <Select value={agent} onValueChange={setAgent}>
          <SelectTrigger id="rs-agent">
            <SelectValue placeholder={agents === null ? 'Loading agents...' : 'Choose an agent'} />
          </SelectTrigger>
          <SelectContent>
            {(agents ?? []).map((a) => (
              <SelectItem key={a.name} value={a.name}>{a.agent_name}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        <p className="text-sm text-steel">Each agent is limited by what the key&apos;s user is allowed to do on your site.</p>
      </div>
      <div className="flex items-center justify-between gap-4">
        <div>
          <Label htmlFor="rs-write">Allow changes</Label>
          <p className="text-sm text-steel">Off: the agent can only read. Turn on to let it create and edit records.</p>
        </div>
        <Switch id="rs-write" checked={toolMode === 'read_write'} onCheckedChange={(on) => setToolMode(on ? 'read_write' : 'read_only')} />
      </div>
      <div className="flex items-center justify-between gap-4">
        <div>
          <Label htmlFor="rs-approve">Ask me before every change</Label>
          <p className="text-sm text-steel">Recommended. The agent waits for your approval before it changes anything.</p>
        </div>
        <Switch id="rs-approve" checked={approval} disabled={toolMode === 'read_only'} onCheckedChange={setApproval} />
      </div>
      <div className="flex items-center justify-between gap-4">
        <div>
          <Label htmlFor="rs-code-reports">Allow Query and Script reports</Label>
          <p className="text-sm text-steel">Off by default. Reports can run code or database queries on your site and may show rows your permissions would normally hide.</p>
        </div>
        <Switch id="rs-code-reports" checked={allowCodeReports} onCheckedChange={(on) => {
            setAllowCodeReports(on);
            if (!on) setCodeAck(false);
          }} />
      </div>
      {allowCodeReports && (
        <Alert variant="warning">
          <AlertDescription>
            <label className="flex items-start gap-2">
              <Checkbox checked={codeAck} onCheckedChange={(v) => setCodeAck(v === true)} className="mt-0.5" />
              <span>{ackText || FALLBACK_CODE_REPORTS_ACK}</span>
            </label>
          </AlertDescription>
        </Alert>
      )}
      {agentsError && (
        <ErrorBox title="Could not load your agents">
          {agentsError}{' '}
          <button type="button" className="underline" onClick={() => { setAgents(null); setAgentsTry((n) => n + 1); }}>Try again</button>
        </ErrorBox>
      )}
      {error && <ErrorBox title="Could not connect the agent">{error}</ErrorBox>}
      <div className="flex items-center gap-3">
        <Button onClick={() => void save()} disabled={busy || !agent || (allowCodeReports && !codeAck)}>{busy ? 'Saving...' : 'Connect agent'}</Button>
        <Link className="text-sm underline" to="/mcp">Skip for now</Link>
      </div>
    </div>
  );
}
