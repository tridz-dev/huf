import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { PageFrame } from '@/layouts/PageFrame';
import { RuntimeDisabledBanner } from '@/components/decision/RuntimeDisabledBanner';
import { DecisionEmptyState } from '@/components/decision/DecisionEmptyState';
import { SetupStepper } from '@/components/decision/setup/SetupStepper';
import { StepPick } from '@/components/decision/setup/StepPick';
import { StepConnect } from '@/components/decision/setup/StepConnect';
import { StepAbilities } from '@/components/decision/setup/StepAbilities';
import { StepDone, StepReview } from '@/components/decision/setup/StepReviewDone';
import {
  buildSetupInput,
  draftFromBackend,
  draftFromEntry,
  validateAbilities,
  plainError,
  validateConnect,
  type WizardDraft,
  type WizardStep,
} from '@/components/decision/setup/setupState';
import {
  getSetupOverview,
  retestSetup,
  setupGenericDeployment,
  type SetupGenericResult,
  type SetupOverview,
  type SetupTestResult,
} from '@/services/decision/decisionSetupApi';

const STEP_TITLES = [
  'Choose a model',
  'Connect to it',
  'What it can answer',
  'Review and test',
  'Result',
];

/** /decision-models/setup: add any decision model without code. */
export default function SetupWizardPage() {
  const navigate = useNavigate();
  const [overview, setOverview] = useState<SetupOverview | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [step, setStep] = useState<WizardStep>(0);
  const [draft, setDraft] = useState<WizardDraft | null>(null);
  const [showErrors, setShowErrors] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [result, setResult] = useState<SetupGenericResult | null>(null);
  const [retest, setRetest] = useState<SetupTestResult | null>(null);
  const [retesting, setRetesting] = useState(false);
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    let cancelled = false;
    getSetupOverview()
      .then((data) => !cancelled && setOverview(data))
      .catch(() => !cancelled && setLoadFailed(true));
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    headingRef.current?.focus();
  }, [step]);

  const entry = useMemo(
    () => overview?.entries.find((e) => e.key === draft?.entryKey) ?? null,
    [overview, draft?.entryKey]
  );
  const providerHasKey = Boolean(draft?.provider);
  const connectErrors = draft && overview ? validateConnect(draft, overview.transports, providerHasKey) : {};
  const abilityErrors = draft ? validateAbilities(draft) : {};

  const patch = (next: Partial<WizardDraft>) => setDraft((d) => (d ? { ...d, ...next } : d));
  const go = (next: WizardStep) => {
    setShowErrors(false);
    setSaveError(null);
    setStep(next);
  };

  const next = () => {
    if (step === 0 && draft) return go(1);
    if (step === 1) {
      if (Object.keys(connectErrors).length) return setShowErrors(true);
      return go(2);
    }
    if (step === 2) {
      if (Object.keys(abilityErrors).length) return setShowErrors(true);
      return go(3);
    }
  };

  const save = async () => {
    if (!draft) return;
    setSaving(true);
    setSaveError(null);
    try {
      setResult(await setupGenericDeployment(buildSetupInput(draft)));
      setRetest(null);
      go(4);
    } catch (error) {
      // Stay on the review step and show the reason next to the button, not only in a toast.
      setSaveError(plainError(getFrappeErrorMessage(error)));
    } finally {
      setSaving(false);
    }
  };

  const runRetest = async () => {
    if (!result) return;
    setRetesting(true);
    try {
      setRetest(await retestSetup(result.deployment));
    } catch {
      // Error shown by the API layer.
    } finally {
      setRetesting(false);
    }
  };

  let body: React.ReactNode;
  if (loadFailed) {
    body = <DecisionEmptyState title="Could not load the model list" description="Reload the page to try again. You need the decision admin role to add models." />;
  } else if (!overview) {
    body = (
      <div className="space-y-3" role="status" aria-label="Loading models">
        <Skeleton className="h-10 w-72" />
        <Skeleton className="h-20 w-full" />
        <Skeleton className="h-20 w-full" />
      </div>
    );
  } else if (step === 0) {
    body = (
      <StepPick
        entries={overview.entries}
        backends={overview.backends}
        selectedKey={draft?.entryKey ?? ''}
        onPickEntry={(e) => setDraft(draftFromEntry(e))}
        onPickBackend={(b) => setDraft(draftFromBackend(b))}
      />
    );
  } else if (draft && step === 1) {
    body = <StepConnect draft={draft} entry={entry} transports={overview.transports} errors={connectErrors} showErrors={showErrors} onChange={patch} />;
  } else if (draft && step === 2) {
    body = <StepAbilities draft={draft} backends={overview.backends} errors={abilityErrors} showErrors={showErrors} onChange={patch} />;
  } else if (draft && step === 3) {
    body = <StepReview draft={draft} providerLabel={draft.provider} backends={overview.backends} transports={overview.transports} saveError={saveError} />;
  } else if (result) {
    body = <StepDone result={result} retest={retest} testing={retesting} onRetest={runRetest} onBack={() => go(1)} />;
  }

  return (
    <PageFrame title="Add a decision model">
      <div className="mx-auto w-full max-w-3xl space-y-6 px-4 py-6">
        <RuntimeDisabledBanner />
        <SetupStepper current={step} />
        <div>
          <h2 ref={headingRef} tabIndex={-1} className="mb-4 text-lg text-ink outline-none">
            {STEP_TITLES[step]}
          </h2>
          {body}
        </div>
        {overview && step < 4 && (
          <div className="flex flex-wrap justify-between gap-2 border-t border-line pt-4">
            <Button type="button" variant="outline" onClick={() => (step === 0 ? navigate('/decision-models') : go((step - 1) as WizardStep))}>
              {step === 0 ? 'Cancel' : 'Back'}
            </Button>
            {step < 3 ? (
              <Button type="button" onClick={next} disabled={step === 0 && !draft}>
                Continue
              </Button>
            ) : (
              <Button type="button" onClick={save} disabled={saving}>
                {saving ? (<><Loader2 aria-hidden="true" className="mr-2 h-4 w-4 animate-spin" />Adding and testing...</>) : 'Add model and test'}
              </Button>
            )}
          </div>
        )}
      </div>
    </PageFrame>
  );
}
