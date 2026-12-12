import { useState } from 'react';
import { NativeSelect } from '@/components/ui/select';
import { useSearchParams } from 'react-router-dom';
import { Terminal } from 'lucide-react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import { frappe } from '@/lib/frappe-sdk';

export { DeviceApprovalPage };
export default DeviceApprovalPage;

const BASE = '/huf/api/v1/auth/device';
const EXPIRY_CHOICES = [7, 30, 90, 180, 365];

interface DeviceLogin {
  client_name: string;
  requested_scopes: string[];
  expires_at: string;
  default_expires_in_days: number;
}

type Outcome = 'approved' | 'denied' | null;

interface Envelope<T> {
  data: T;
}

function errorMessage(err: unknown): string {
  const body = (err as { response?: { data?: { error?: { message?: string } } } })?.response?.data;
  return body?.error?.message || (err as Error)?.message || 'Something went wrong.';
}

function DeviceApprovalPage() {
  const [params] = useSearchParams();
  const [userCode, setUserCode] = useState(params.get('user_code') ?? '');
  const [login, setLogin] = useState<DeviceLogin | null>(null);
  const [scopes, setScopes] = useState<string[]>([]);
  const [days, setDays] = useState(90);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<Outcome>(null);

  const lookup = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await frappe.axios.get<Envelope<DeviceLogin>>(`${BASE}/lookup`, {
        params: { user_code: userCode.trim() },
      });
      const data = res.data.data;
      setLogin(data);
      setScopes(data.requested_scopes);
      setDays(data.default_expires_in_days);
    } catch (err) {
      setLogin(null);
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const decide = async (decision: 'approve' | 'deny') => {
    setBusy(true);
    setError(null);
    try {
      await frappe.axios.post(`${BASE}/approve`, {
        user_code: userCode.trim(),
        decision,
        scopes,
        expires_in_days: days,
      });
      setOutcome(decision === 'approve' ? 'approved' : 'denied');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const toggle = (scope: string) =>
    setScopes((prev) => (prev.includes(scope) ? prev.filter((s) => s !== scope) : [...prev, scope]));

  return (
    <div className="h-full overflow-auto">
      <div className="p-6 max-w-xl mx-auto space-y-6">
        <div className="flex items-center gap-3">
          <Terminal className="w-6 h-6 text-muted-foreground" />
          <div>
            <h1 className="text-2xl font-bold">Authorize CLI login</h1>
            <p className="text-sm text-muted-foreground">
              Approve a HUF command-line client to act on your behalf with a new API key.
            </p>
          </div>
        </div>

        {outcome ? (
          <Card>
            <CardHeader>
              <CardTitle>{outcome === 'approved' ? 'Login approved' : 'Login denied'}</CardTitle>
              <CardDescription>
                {outcome === 'approved'
                  ? 'You can return to your terminal. The key was sent to the CLI and is not shown here.'
                  : 'The CLI was refused access. You can close this page.'}
              </CardDescription>
            </CardHeader>
          </Card>
        ) : (
          <Card>
            <CardHeader>
              <CardTitle>{login ? `Request from ${login.client_name}` : 'Enter the code'}</CardTitle>
              <CardDescription>
                {login
                  ? 'Only approve if you started this login yourself.'
                  : 'Enter the code shown in your terminal.'}
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="space-y-2">
                <Label htmlFor="user-code">Code</Label>
                <div className="flex gap-2">
                  <Input
                    id="user-code"
                    value={userCode}
                    disabled={!!login}
                    placeholder="ABCD-EFGH"
                    onChange={(e) => setUserCode(e.target.value)}
                  />
                  {!login && (
                    <Button onClick={lookup} disabled={busy || !userCode.trim()}>
                      Continue
                    </Button>
                  )}
                </div>
              </div>

              {login && (
                <>
                  <div className="space-y-2">
                    <Label>Permissions</Label>
                    {login.requested_scopes.map((scope) => (
                      <div key={scope} className="flex items-center gap-2">
                        <Checkbox
                          id={`scope-${scope}`}
                          checked={scopes.includes(scope)}
                          onCheckedChange={() => toggle(scope)}
                        />
                        <Label htmlFor={`scope-${scope}`} className="font-normal font-mono text-xs">
                          {scope}
                        </Label>
                      </div>
                    ))}
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="expiry">Key expires after</Label>
                    <NativeSelect
                      id="expiry"
                      className="block w-full"
                      value={days}
                      onChange={(e) => setDays(Number(e.target.value))}
                    >
                      {EXPIRY_CHOICES.map((d) => (
                        <option key={d} value={d}>
                          {d} days
                        </option>
                      ))}
                    </NativeSelect>
                  </div>
                  <div className="flex gap-2">
                    <Button onClick={() => decide('approve')} disabled={busy || scopes.length === 0}>
                      Approve
                    </Button>
                    <Button variant="outline" onClick={() => decide('deny')} disabled={busy}>
                      Deny
                    </Button>
                  </div>
                </>
              )}

              {error && (
                <p role="alert" className="text-sm text-destructive">
                  {error}
                </p>
              )}
            </CardContent>
          </Card>
        )}
      </div>
    </div>
  );
}
