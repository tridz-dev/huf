import { CheckCircle2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Switch } from '@/components/ui/switch';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { getAvailableAgents } from '@/services/gatewayApi';
import { bindAgentToCredential, getCodeReportsNotice, type RemoteCredential, type RemoteSite, type ToolMode } from '@/services/remote-sites/remoteSitesApi';
import { ErrorBox } from './wizardErrors';

/** Used when the server does not send code_reports_ack_text. */
const FALLBACK_CODE_REPORTS_ACK =
  'I understand that Query and Script reports run code or database queries on your site and may show rows that this user\'s permissions would normally hide.';

export function BindStep({ credential, site, remoteUser }: { credential: RemoteCredential; site: RemoteSite | null; remoteUser: string }) {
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
            <Label className="flex items-start gap-2 font-normal">
              <Checkbox checked={codeAck} onCheckedChange={(v) => setCodeAck(v === true)} className="mt-0.5" />
              <span>{ackText || FALLBACK_CODE_REPORTS_ACK}</span>
            </Label>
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
