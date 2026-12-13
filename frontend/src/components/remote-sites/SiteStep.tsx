import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { addRemoteSite, type RemoteSite } from '@/services/remote-sites/remoteSitesApi';
import { ErrorBox } from './wizardErrors';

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

export function SiteStep({ onDone }: { onDone: (site: RemoteSite) => void }) {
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
