import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';
import { BindStep } from '@/components/remote-sites/BindStep';
import { KeyStep as CredentialStep } from '@/components/remote-sites/KeyStep';
import { PrepareStep } from '@/components/remote-sites/PrepareStep';
import { ReplacedStep, type ReplacedKey } from '@/components/remote-sites/ReplacedStep';
import { ResultStep } from '@/components/remote-sites/ResultStep';
import { SiteStep } from '@/components/remote-sites/SiteStep';
import { ErrorBox } from '@/components/remote-sites/wizardErrors';
import { PageFrame } from '@/layouts/PageFrame';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { listRemoteSites, type RemoteCredential, type RemoteSite } from '@/services/remote-sites/remoteSitesApi';

const STEPS = ['Site address', 'Prepare your site', 'Key and secret', 'Test and check', 'Pick an agent'];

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
