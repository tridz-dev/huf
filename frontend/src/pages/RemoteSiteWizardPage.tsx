import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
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

const STEPS = ['Site address', 'Key and secret', 'What the key can do', 'Pick an agent'];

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
        {step === 1 && site && (
          <CredentialStep
            site={site}
            onBack={() => setStep(0)}
            onDone={(c, p) => {
              setCredential(c);
              setProbe(p);
              setStep(2);
            }}
          />
        )}
        {step === 2 && site && probe && (
          <ResultStep
            site={site}
            probe={probe}
            onBack={() => setStep(1)}
            onContinue={() => setStep(3)}
          />
        )}
        {step === 3 && credential && <BindStep credential={credential} />}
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

  const next = async () => {
    setBusy(true);
    setError(null);
    try {
      onDone(await addRemoteSite(url.trim(), name.trim()));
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
        <p className="text-sm text-steel">The web address you use to open your site. It must start with https://.</p>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="rs-name">Friendly name (optional)</Label>
        <Input id="rs-name" value={name} onChange={(e) => setName(e.target.value)} />
        <p className="text-sm text-steel">Only for you, so you can tell sites apart.</p>
      </div>
      {error && <ErrorBox title="We cannot use that address">{error}</ErrorBox>}
      <Button onClick={() => void next()} disabled={busy || !url.trim()}>
        {busy ? 'Looking for your site...' : 'Continue'}
      </Button>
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
  onDone: (credential: RemoteCredential, probe: ProbeResult) => void;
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
      const saved = await saveCredential(site.name, 'agent', key.trim(), secret.trim());
      const result = await probeCredential(saved.name);
      if (result.error_code && !result.tier) setFailure({ title: 'The check did not pass', text: result.friendly_message });
      else onDone(saved, result);
    } catch (e) {
      setFailure({ title: 'The check did not pass', text: getFrappeErrorMessage(e) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-medium">Create a key on your site, then paste it here</h2>
      <ol className="list-decimal space-y-2 pl-5 text-sm">
        <li>
          Turn on MCP: open <a className="underline" href={`${site.site_url}/app/system-settings`} target="_blank" rel="noreferrer">System Settings</a> on your site, tick &quot;Enable MCP&quot; and save.
        </li>
        <li>
          Pick or create a normal user for Huf in <a className="underline" href={`${site.site_url}/app/user`} target="_blank" rel="noreferrer">Users</a>. Give it only the roles it needs (for example Sales User) plus &quot;Desk User&quot;. Whatever this user can do, the agent can do. Nothing more.
        </li>
        <li>
          Open that user, scroll to &quot;API Access&quot; and click &quot;Generate Keys&quot;. Copy the secret now, it is shown only once.
        </li>
      </ol>
      <Alert>
        <AlertDescription>Do not use the Administrator user or a user with System Manager. Create a normal user for the agent.</AlertDescription>
      </Alert>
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
      {failure && <ErrorBox title={failure.title}>{failure.text}</ErrorBox>}
      <div className="flex gap-3">
        <Button variant="outline" onClick={onBack} disabled={busy}>Back</Button>
        <Button onClick={() => void check()} disabled={busy || !key.trim() || !secret.trim()}>
          {busy ? 'Checking with your site...' : 'Save and check'}
        </Button>
      </div>
    </div>
  );
}

function ResultStep({
  site,
  probe,
  onBack,
  onContinue,
}: {
  site: RemoteSite;
  probe: ProbeResult;
  onBack: () => void;
  onContinue: () => void;
}) {
  const info = probe.tier ? TIER_TEXT[probe.tier] : null;
  return (
    <div className="space-y-4">
      <h2 className="text-lg font-medium">What can this key do?</h2>
      <p className="text-sm">
        Connected to <strong>{site.site_name}</strong>. Huf will act as <strong>{probe.remote_user || 'the key user'}</strong>
        {probe.remote_roles?.length ? <> (roles: {probe.remote_roles.join(', ')})</> : null}.
      </p>
      {info && (
        <div className="flex items-center gap-2">
          <Badge variant={probe.bindable ? 'pill-success' : 'pill-danger'}>{info.label}</Badge>
          <span className="text-sm">{info.text}</span>
        </div>
      )}
      {!probe.bindable && (
        <ErrorBox title="Choose a limited key for agents">
          {probe.friendly_message}
          {probe.reasons.length > 0 && (
            <ul className="mt-2 list-disc pl-5">
              {probe.reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          )}
        </ErrorBox>
      )}
      <div className="flex gap-3">
        <Button variant="outline" onClick={onBack}>{probe.bindable ? 'Back' : 'Use a different key'}</Button>
        {probe.bindable && <Button onClick={onContinue}>Continue to agents</Button>}
      </div>
    </div>
  );
}

function BindStep({ credential }: { credential: RemoteCredential }) {
  const navigate = useNavigate();
  const [agents, setAgents] = useState<{ name: string; agent_name: string }[] | null>(null);
  const [agent, setAgent] = useState('');
  const [toolMode, setToolMode] = useState<ToolMode>('read_only');
  const [approval, setApproval] = useState(true);
  const [allowCodeReports, setAllowCodeReports] = useState(false);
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
      await bindAgentToCredential({ agent, credential: credential.name, toolMode, requireWriteApproval: approval, allowCodeReports });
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
        <Switch id="rs-code-reports" checked={allowCodeReports} onCheckedChange={setAllowCodeReports} />
      </div>
      {error && <ErrorBox title="Could not connect the agent">{error}</ErrorBox>}
      <div className="flex items-center gap-3">
        <Button onClick={() => void save()} disabled={busy || !agent}>{busy ? 'Saving...' : 'Connect agent'}</Button>
        <Link className="text-sm underline" to="/mcp">Skip for now</Link>
      </div>
    </div>
  );
}
