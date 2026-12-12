import { useCallback, useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import {
  getBillingAccounts,
  getBillingReconciliation,
  saveBillingAccount,
  syncBillingNow,
  testBillingAccount,
  type BillingAccountDoc,
} from '@/services/billing/billingApi';

const BILLING_APIS = ['OpenAI Costs', 'Anthropic Cost Report'];

function defaultApi(provider: string): string {
  return /anthropic|claude/i.test(provider) ? 'Anthropic Cost Report' : 'OpenAI Costs';
}

/** Billing account for a saved provider: where Huf reads the amounts the provider actually billed. */
export function BillingAccountSection({ provider }: { provider: string }) {
  const [account, setAccount] = useState<BillingAccountDoc | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [flagOn, setFlagOn] = useState(false);
  const [billingApi, setBillingApi] = useState(defaultApi(provider));
  const [scope, setScope] = useState('');
  const [enabled, setEnabled] = useState(true);
  const [key, setKey] = useState('');
  const [busy, setBusy] = useState<'save' | 'test' | 'sync' | null>(null);
  const [testMessage, setTestMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const [accounts, recon] = await Promise.all([getBillingAccounts(provider), getBillingReconciliation()]);
      setFlagOn(recon.enabled);
      const a = accounts[0] ?? null;
      setAccount(a);
      if (a) {
        setBillingApi(a.billing_api);
        setScope(a.org_scope ?? '');
        setEnabled(!!a.enabled);
      }
    } catch {
      setAccount(null);
    } finally {
      setLoaded(true);
    }
  }, [provider]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!loaded) return <Loader2 className="h-4 w-4 animate-spin text-steel-soft" />;

  const run = async (kind: 'save' | 'test' | 'sync', fn: () => Promise<void>) => {
    setBusy(kind);
    try {
      await fn();
    } catch (e) {
      toast.error(getFrappeErrorMessage(e) || 'Something went wrong');
    } finally {
      setBusy(null);
    }
  };

  const save = () =>
    run('save', async () => {
      await saveBillingAccount(account?.name ?? null, {
        provider,
        billing_api: billingApi,
        enabled: enabled ? 1 : 0,
        org_scope: scope,
        ...(key ? { admin_api_key: key } : {}),
      });
      setKey('');
      toast.success('Billing account saved');
      await load();
    });

  const test = () =>
    run('test', async () => {
      if (!account) return;
      const res = await testBillingAccount(account.name);
      setTestMessage(
        res.ok
          ? { ok: true, text: `Connected. Read ${res.rows} billed rows.` }
          : { ok: false, text: res.error || 'The provider refused the request.' },
      );
    });

  const sync = () =>
    run('sync', async () => {
      if (!account) return;
      const [res] = await syncBillingNow(account.name);
      if (res?.ok) toast.success('Billed costs synced');
      else toast.error(res?.error || 'Sync failed');
      await load();
    });

  return (
    <div className="space-y-3 rounded-md border p-3" data-testid="billing-account">
      <Label>Billing account</Label>
      <p className="text-meta text-steel-soft">
        Lets Huf compare its estimates with what the provider billed. Use a read-only or usage-scoped admin key where the
        provider allows it. The key is write-only and never shown again.
      </p>
      <div className="grid grid-cols-2 gap-2">
        <div className="space-y-1">
          <Label>Billing report</Label>
          <Select value={billingApi} onValueChange={setBillingApi}>
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {BILLING_APIS.map((a) => (
                <SelectItem key={a} value={a}>
                  {a}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="billing_scope">Organization or workspace ID</Label>
          <Input id="billing_scope" value={scope} onChange={(e) => setScope(e.target.value)} placeholder="Optional" />
        </div>
      </div>
      <div className="space-y-1">
        <Label htmlFor="billing_admin_key">Admin key</Label>
        <Input
          id="billing_admin_key"
          type="password"
          autoComplete="new-password"
          value={key}
          onChange={(e) => setKey(e.target.value)}
          placeholder={account ? 'Saved. Enter a new key to replace it.' : 'Enter admin key'}
        />
      </div>
      <div className="flex items-center gap-2">
        <Checkbox id="billing_enabled" checked={enabled} onCheckedChange={(c) => setEnabled(c === true)} />
        <Label htmlFor="billing_enabled" weight="normal" className="cursor-pointer">
          Include in daily sync
        </Label>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" onClick={save} disabled={busy !== null || (!account && !key)}>
          {busy === 'save' && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
          Save billing account
        </Button>
        <Button type="button" size="sm" variant="outline" onClick={test} disabled={busy !== null || !account}>
          {busy === 'test' && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
          Test
        </Button>
        <Button type="button" size="sm" variant="outline" onClick={sync} disabled={busy !== null || !account || !flagOn}>
          {busy === 'sync' && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
          Sync now
        </Button>
      </div>
      {!flagOn && (
        <p className="text-meta text-steel-soft">
          Syncing is off. Turn on billed cost comparison in Agent Settings to sync. Test still works.
        </p>
      )}
      {testMessage && (
        <p className={testMessage.ok ? 'text-meta text-good' : 'text-meta text-destructive'}>{testMessage.text}</p>
      )}
      {account && (
        <p className="text-meta text-steel-soft" data-testid="billing-last-sync">
          Last synced {account.last_synced_at ?? 'never'}
          {account.last_sync_status ? ` · ${account.last_sync_status}` : ''}
          {account.last_sync_error ? ` · ${account.last_sync_error}` : ''}
        </p>
      )}
    </div>
  );
}
