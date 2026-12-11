import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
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
  'I understand that Query and Script reports run code or raw queries on the remote site and may show rows that this user\'s permissions would normally hide.';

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
  const [probe, setProbe] = useState<ProbeResult | null>(null);

  return (
    <PageFrame title="Connect a Frappe site">
      <div className="mx-auto w-full max-w-xl space-y-6 p-4">
        <ol className="flex flex-wrap gap-2 text-sm" aria-label="Steps">
          {STEPS.map((title, i) => (
            <li key={title} aria-current={i === step ? 'step' : undefined}>
              <Badge variant={i === step ? 'pill-info' : 'pill-neutral'}>
                {i + 1}. {title}
              </Badge>
            </li>
          ))}
        </ol>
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
            onBack={() => setStep(2)}
            onContinue={(p) => {
              setProbe(p);
              setStep(4);
            }}
          />
        )}
        {step === 4 && credential && <BindStep credential={credential} ackText={probe?.code_reports_ack_text} />}
      </div>
    </PageFrame>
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
      {error && <ErrorBox title="We cannot use that address">{error}</ErrorBox>}
      <Button onClick={() => void next()} disabled={busy || !norm.url || !!norm.error}>
        {busy ? 'Looking for your site...' : 'Continue'}
      </Button>
    </div>
  );
}

function PrepareStep({ site, onBack, onDone }: { site: RemoteSite; onBack: () => void; onDone: () => void }) {
  const [ticked, setTicked] = useState<boolean[]>([false, false, false]);
  const rows = [
    {
      title: 'Turn on MCP.',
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

function CredentialStep({
  site,
  onBack,
  onDone,
}: {
  site: RemoteSite;
  onBack: () => void;
  onDone: (credential: RemoteCredential) => void;
}) {
  const [key, setKey] = useState('');
  const [secret, setSecret] = useState('');
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<{ title: string; text: string } | null>(null);

  const onKey = (value: string) => {
    // Pasting "key:secret" fills both fields.
    const parts = value.split(':');
    if (parts.length === 2 && parts[0] && parts[1]) {
      setKey(parts[0].trim());
      setSecret(parts[1].trim());
    } else setKey(value);
  };

  const check = async () => {
    setBusy(true);
    setFailure(null);
    try {
      // The server checks the key first and stores nothing unless an agent may use it.
      const saved = await saveCredential(site.name, 'agent', key.trim(), secret.trim());
      if (saved.error_code || saved.tier === 'builder') {
        setFailure({ title: 'This key cannot be used', text: saved.friendly_message || 'The site did not accept this key.' });
      } else onDone(saved);
    } catch (e) {
      setFailure({ title: 'The check did not pass', text: getFrappeErrorMessage(e) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-medium">Paste the key and secret</h2>
      <div className="space-y-1.5">
        <Label htmlFor="rs-key">API key</Label>
        <Input id="rs-key" value={key} onChange={(e) => onKey(e.target.value)} autoComplete="off" />
        <p className="text-sm text-steel">A short code from the user&apos;s &quot;API Access&quot; section.</p>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="rs-secret">API secret</Label>
        <Input id="rs-secret" type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} />
        <p className="text-sm text-steel">The long code shown once when you generated the keys.</p>
      </div>
      {failure && (
        <ErrorBox title={failure.title}>
          {failure.text}{' '}
          <button type="button" className="underline" onClick={onBack}>Back to step 2</button>
        </ErrorBox>
      )}
      <div className="flex gap-3">
        <Button variant="outline" onClick={onBack} disabled={busy}>Back</Button>
        <Button onClick={() => void check()} disabled={busy || !key.trim() || !secret.trim()}>
          {busy ? 'Checking with your site...' : 'Save and check'}
        </Button>
      </div>
    </div>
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

function ResultStep({
  site,
  credential,
  onBack,
  onContinue,
}: {
  site: RemoteSite;
  credential: RemoteCredential;
  onBack: () => void;
  onContinue: (probe: ProbeResult) => void;
}) {
  const [probe, setProbe] = useState<ProbeResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState(0);

  useEffect(() => {
    let live = true;
    probeCredential(credential.name)
      .then((r) => live && setProbe(r))
      .catch((e) => live && setError(getFrappeErrorMessage(e)));
    return () => {
      live = false;
    };
  }, [credential.name]);

  // Reveal the checklist one line at a time once the result is in (no streaming; the result is already complete).
  const total = probe && !(probe.error_code && !probe.tier) ? CHECKS.length : 0;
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
      <ul className="space-y-1 text-sm" aria-label="Checks">
        {CHECKS.map((t, i) => {
          const ok = i < shown;
          const bad = failed && !!probe;
          return (
            <li key={t} className={ok || bad ? '' : 'text-steel'}>
              {bad ? 'Not checked' : ok ? 'OK' : 'Waiting...'} - {t}
            </li>
          );
        })}
      </ul>
      {error && <ErrorBox title="The check did not pass">{error}</ErrorBox>}
      {failed && probe && <ErrorBox title="The check did not pass">{probe.friendly_message}</ErrorBox>}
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
              {probe.remote_roles?.length ? <li><strong>Roles:</strong> {probe.remote_roles.join(', ')}</li> : null}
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
                Agents using this key will ask you to approve every change unless you turn that off per tool.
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

function BindStep({ credential, ackText }: { credential: RemoteCredential; ackText?: string }) {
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

  useEffect(() => {
    let live = true;
    void getAvailableAgents().then((a) => live && setAgents(a));
    return () => {
      live = false;
    };
  }, []);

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
        <h2 className="text-lg font-medium">Done</h2>
        <p className="text-sm">Try asking the agent: &quot;Show me my latest customers.&quot;</p>
        <Button onClick={() => navigate('/mcp')}>Back to MCP servers</Button>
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
          <p className="text-sm text-steel">Off by default. Reports can run code or raw queries on the remote and may show rows your permissions would normally hide.</p>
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
      {error && <ErrorBox title="Could not connect the agent">{error}</ErrorBox>}
      <div className="flex items-center gap-3">
        <Button onClick={() => void save()} disabled={busy || !agent || (allowCodeReports && !codeAck)}>{busy ? 'Saving...' : 'Connect agent'}</Button>
        <Link className="text-sm underline" to="/mcp">Skip for now</Link>
      </div>
    </div>
  );
}
