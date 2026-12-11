import { AlertCircle, ExternalLink } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { StatusSentence } from '@/components/patterns';
import type { SetupGenericResult, SetupTestResult } from '@/services/decision/decisionSetupApi';
import type { SetupBackend } from '@/services/decision/decisionSetupApi';
import type { TransportInfo } from '@/types/decision.types';
import { cleanBaseUrl, cleanEndpointPath, methodLabel, usesKey, type WizardDraft } from './setupState';

function Row({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap gap-x-3 py-1.5">
      <dt className="w-32 shrink-0 text-steel">{term}</dt>
      <dd className="min-w-0 break-words text-ink">{children}</dd>
    </div>
  );
}

/** Step 4: review what will be created, before anything is saved. */
export function StepReview({ draft, providerLabel, backends = [], transports = [], saveError }: {
  draft: WizardDraft;
  providerLabel: string;
  backends?: SetupBackend[];
  transports?: TransportInfo[];
  saveError?: string | null;
}) {
  const protocolLabel = transports.find((t) => t.id === draft.wireProtocol)?.label ?? '';
  const protocol = protocolLabel || draft.wireProtocol;
  const keyText = !usesKey(draft)
    ? draft.auth === 'none' || draft.authChoice === 'none'
      ? 'No key. Huf sends none (self-hosted endpoint)'
      : 'No key chosen yet'
    : draft.apiKey
      ? providerLabel ? `New key, saved encrypted on provider ${providerLabel}` : 'New key, saved encrypted on a new provider'
      : providerLabel ? `Saved key on provider ${providerLabel}` : 'No key yet';
  return (
    <div className="space-y-3">
      <p className="text-ui-text text-steel">
        Huf will save this model, then send one small test question. Nothing is turned on until the test passes.
      </p>
      {saveError && (
        <div role="alert" className="flex gap-3 rounded border border-destructive p-3 text-ui-text">
          <AlertCircle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-destructive" />
          <div className="space-y-1">
            <p className="text-ink">The model could not be saved.</p>
            <p className="text-steel">{saveError}</p>
          </div>
        </div>
      )}
      <dl className="divide-y divide-line rounded border border-line px-3 text-ui-text">
        <Row term="Name">{draft.label}</Row>
        <Row term="Decision method">{methodLabel(draft, backends, protocolLabel)}</Row>
        {!draft.local && (
          <>
            <Row term="Model id"><span className="font-mono">{draft.modelId}</span></Row>
            <Row term="Reaches it at"><span className="font-mono">{cleanBaseUrl(draft.baseUrl) || 'provider default'}{cleanEndpointPath(draft.endpointPath)}</span></Row>
            <Row term="Wire protocol">{protocol}</Row>
            <Row term="Key">{keyText}</Row>
          </>
        )}
      </dl>
    </div>
  );
}

interface StepDoneProps {
  result: SetupGenericResult;
  retest: SetupTestResult | null;
  testing: boolean;
  onRetest: () => void;
  onBack: () => void;
}

/** Step 5: outcome of the connection test, with the next move in plain words. */
export function StepDone({ result, retest, testing, onRetest, onBack }: StepDoneProps) {
  const test = retest ?? result.test;
  const runtimeOff = test.status === 'skipped';
  return (
    <div className="space-y-4" aria-live="polite">
      {test.status === 'success' && (
        <StatusSentence tone="ready" parts={[<span key="m">{test.message}</span>, <span key="l" className="font-mono">{test.latency_ms} ms</span>]} />
      )}
      {runtimeOff && (
        <div role="status" className="flex gap-3 rounded border border-line bg-paper-soft p-3 text-ui-text">
          <AlertCircle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
          <div className="space-y-2">
            <p className="text-ink">The model is saved but not tested. The Decision Runtime is off.</p>
            <p className="text-steel">
              The kill switch in Agent Settings stops every decision on this site. You can keep setting things up while it is off.
              When you are ready, turn on <span className="text-ink">Decision Runtime</span> there, then test again.
            </p>
            <Button asChild variant="outline" size="sm">
              <Link to="/settings">Open Agent Settings <ExternalLink aria-hidden="true" className="ml-1.5 h-3.5 w-3.5" /></Link>
            </Button>
          </div>
        </div>
      )}
      {test.status === 'failed' && (
        <div role="alert" className="flex gap-3 rounded border border-destructive p-3 text-ui-text">
          <AlertCircle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-destructive" />
          <div className="space-y-1">
            <p className="text-ink">The connection test failed.</p>
            <p className="text-steel">{test.message}</p>
            <p className="text-steel">The model was saved switched off. Fix the details, then test again.</p>
          </div>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {test.status !== 'success' && (
          <Button type="button" variant="outline" size="sm" onClick={onBack}>Change connection details</Button>
        )}
        {test.status !== 'skipped' && (
          <Button type="button" variant="outline" size="sm" disabled={testing} onClick={onRetest}>
            {testing ? 'Testing...' : 'Test again'}
          </Button>
        )}
        {runtimeOff && (
          <Button type="button" variant="outline" size="sm" disabled={testing} onClick={onRetest}>
            {testing ? 'Testing...' : 'Test connection'}
          </Button>
        )}
        <Button asChild size="sm">
          <Link to="/decision-models">Go to decision models</Link>
        </Button>
      </div>
    </div>
  );
}
