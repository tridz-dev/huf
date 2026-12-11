import { AlertCircle } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { useDecisionCapabilities } from '@/components/decision/capabilities/useDecisionCapabilities';

/**
 * Banner shown when the Decision Runtime is disabled (kill switch off).
 *
 * Reads Agent Settings.decision_runtime_enabled and renders an Alert explaining
 * the runtime is off and linking to Agent Settings for users with the right capability.
 * Renders nothing when the runtime is on.
 */
export function RuntimeDisabledBanner() {
  const { canAdmin, runtimeEnabled } = useDecisionCapabilities();

  // Unknown (loading or unreachable) shows nothing rather than claiming the runtime is off.
  if (runtimeEnabled !== false) {
    return null;
  }

  return (
    <Alert variant="warning" className="mb-4">
      <AlertCircle className="h-4 w-4" />
      <AlertTitle>Decision Runtime is off</AlertTitle>
      <AlertDescription>
        Decision Runtime is turned off, so policies are skipped. Turn it on in{' '}
        {canAdmin ? (
          <Link to="/settings" className="underline hover:no-underline font-medium">
            Agent Settings
          </Link>
        ) : (
          <span className="font-medium">Agent Settings</span>
        )}{' '}
        to use decision policies and deployments.
      </AlertDescription>
    </Alert>
  );
}
