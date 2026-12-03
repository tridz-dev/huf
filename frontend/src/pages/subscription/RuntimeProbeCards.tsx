import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { type SubscriptionAuthChallenge, type SubscriptionRuntimeProbeResult } from '@/services/subscription/runtimeApi';


export function RuntimeProbeCards({ testResult, authChallenge }: { testResult: SubscriptionRuntimeProbeResult | null; authChallenge: SubscriptionAuthChallenge | null }) {
  return (
    <>
        {testResult && (
          <Card className="border-line bg-panel">
            <CardHeader>
              <CardTitle className="text-subtitle">Test result</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-2 sm:grid-cols-2 text-sm">
              <div>
                <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Success</span>
                <span className="font-body text-ui-text text-ink">{testResult.success ? 'Yes' : 'No'}</span>
              </div>
              <div>
                <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Version</span>
                <span className="font-mono text-micro text-ink">{testResult.version || 'Unknown'}</span>
              </div>
              <div>
                <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Authenticated</span>
                <span className="font-body text-ui-text text-ink">{testResult.authenticated ? 'Yes' : 'No'}</span>
              </div>
              {testResult.error && (
                <div className="sm:col-span-2">
                  <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Error</span>
                  <span className="font-mono text-micro text-destructive break-words">{testResult.error}</span>
                </div>
              )}
            </CardContent>
          </Card>
        )}
        {authChallenge && (
          <Card className="border-line bg-panel">
            <CardHeader>
              <CardTitle className="text-subtitle">Authentication challenge</CardTitle>
              <CardDescription className="font-body text-ui-text text-steel">
                Follow the instructions below to finish signing in. This runtime will move to "Ready" once the
                CLI session confirms.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-3 sm:grid-cols-2 text-sm">
              <div>
                <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Status</span>
                <span className="font-body text-ui-text text-ink">{authChallenge.status}</span>
              </div>
              {authChallenge.mode && (
                <div>
                  <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Mode</span>
                  <span className="font-mono text-micro text-ink">{authChallenge.mode}</span>
                </div>
              )}
              {authChallenge.verification_url && (
                <div>
                  <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Verification URL</span>
                  <a
                    href={authChallenge.verification_url}
                    target="_blank"
                    rel="noreferrer"
                    className="font-mono text-micro text-ink underline break-all"
                  >
                    {authChallenge.verification_url}
                  </a>
                </div>
              )}
              {authChallenge.user_code && (
                <div>
                  <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Code</span>
                  <span className="font-mono text-ui-text text-ink">{authChallenge.user_code}</span>
                </div>
              )}
              {authChallenge.safe_instructions && (
                <div className="sm:col-span-2">
                  <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Instructions</span>
                  <span className="font-body text-ui-text text-ink whitespace-pre-wrap">{authChallenge.safe_instructions}</span>
                </div>
              )}
            </CardContent>
          </Card>
        )}
    </>
  );
}
