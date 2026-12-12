import { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { listRemoteSites, saveCredential, type RemoteCredential, type RemoteSite } from '@/services/remote-sites/remoteSitesApi';
import { ErrorBox, NextStepError, errorTitle } from './wizardErrors';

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

export function KeyStep({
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
