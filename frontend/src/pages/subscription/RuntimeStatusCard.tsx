import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { StatusDot } from '@/components/dashboard';
import { ShieldCheck } from 'lucide-react';
import { type SubscriptionRuntimeDoc } from '@/services/subscription/runtimeApi';


const AUTH_STATUS_LABELS: Record<string, string> = {
  unknown: 'Unknown',
  ready: 'Ready',
  required: 'Required',
  waiting_user: 'Waiting on you',
  verifying: 'Verifying',
  failed: 'Failed',
};

export function RuntimeStatusCard({ runtimeDoc }: { runtimeDoc: SubscriptionRuntimeDoc }) {
  return (
    <>
          {(
            <Card className="border-line bg-panel">
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-subtitle">
                  <ShieldCheck className="h-5 w-5 text-steel-soft" strokeWidth={1.6} />
                  Status
                </CardTitle>
                <CardDescription className="font-body text-ui-text text-steel">
                  Read-only state captured by the last probe and authentication check
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="grid gap-4 sm:grid-cols-2 border border-line bg-paper p-4 text-sm">
                  <div>
                    <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Detected Version</span>
                    <span className="font-mono text-micro text-ink break-all">
                      {runtimeDoc.detected_version || 'Not detected yet'}
                    </span>
                  </div>

                  <div>
                    <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Last Tested On</span>
                    <span className="font-mono text-micro text-ink">
                      {runtimeDoc.last_tested_on || 'Never'}
                    </span>
                  </div>

                  <div>
                    <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Last Test Status</span>
                    <div className="mt-1 flex items-center gap-2">
                      {runtimeDoc.last_test_status === 'Success' ? (
                        <>
                          <StatusDot variant="ok" />
                          <span className="font-body text-ui-text text-steel">Success</span>
                        </>
                      ) : runtimeDoc.last_test_status ? (
                        <>
                          <StatusDot variant="fail" />
                          <span className="font-body text-ui-text text-steel">{runtimeDoc.last_test_status}</span>
                        </>
                      ) : (
                        <>
                          <StatusDot variant="idle" />
                          <span className="font-body text-ui-text text-steel">Not tested</span>
                        </>
                      )}
                    </div>
                  </div>

                  <div>
                    <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Last Error</span>
                    <span className="font-mono text-micro text-destructive break-words">
                      {runtimeDoc.last_error || 'None'}
                    </span>
                  </div>

                  <div>
                    <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Auth Status</span>
                    <span className="font-body text-ui-text text-ink">
                      {AUTH_STATUS_LABELS[runtimeDoc.auth_status || 'unknown'] || runtimeDoc.auth_status}
                    </span>
                  </div>

                  <div>
                    <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Auth Method</span>
                    <span className="font-mono text-micro text-ink">{runtimeDoc.auth_method || 'N/A'}</span>
                  </div>

                  <div>
                    <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Account Hint</span>
                    <span className="font-mono text-micro text-ink">{runtimeDoc.auth_account_hint || 'N/A'}</span>
                  </div>

                  <div>
                    <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Last Auth Checked</span>
                    <span className="font-mono text-micro text-ink">{runtimeDoc.last_auth_checked_at || 'Never'}</span>
                  </div>

                  <div>
                    <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Last Auth Success</span>
                    <span className="font-mono text-micro text-ink">{runtimeDoc.last_auth_success_at || 'Never'}</span>
                  </div>

                  <div>
                    <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Last Auth Failure</span>
                    <span className="font-mono text-micro text-ink">{runtimeDoc.last_auth_failure_at || 'Never'}</span>
                  </div>

                  <div>
                    <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Auth Error Code</span>
                    <span className="font-mono text-micro text-ink">{runtimeDoc.auth_error_code || 'None'}</span>
                  </div>

                  <div>
                    <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Auth Error Message</span>
                    <span className="font-mono text-micro text-destructive break-words">
                      {runtimeDoc.auth_error_message || 'None'}
                    </span>
                  </div>

                  {runtimeDoc.capabilities_snapshot && (
                    <div className="sm:col-span-2">
                      <span className="font-mono text-eyebrow uppercase tracking-wide text-steel-soft block">Capabilities</span>
                      <pre className="font-mono text-meta text-ink whitespace-pre-wrap break-all mt-1">
                        {runtimeDoc.capabilities_snapshot}
                      </pre>
                    </div>
                  )}
                </div>
              </CardContent>
            </Card>
          )}
    </>
  );
}
