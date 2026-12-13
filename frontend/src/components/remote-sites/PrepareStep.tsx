import { useState } from 'react';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import type { RemoteSite } from '@/services/remote-sites/remoteSitesApi';

export function PrepareStep({ site, onBack, onDone }: { site: RemoteSite; onBack: () => void; onDone: () => void }) {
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
