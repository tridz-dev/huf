import { CheckCircle2 } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import type { RemoteCredential } from '@/services/remote-sites/remoteSitesApi';

export interface ReplacedKey {
  label: string;
  remote_user: string;
  agents: string[];
}

export function ReplacedStep({ credential, replaced }: { credential: RemoteCredential; replaced: ReplacedKey }) {
  const navigate = useNavigate();
  const newUser = credential.remote_user || '';
  const userChanged = !!newUser && !!replaced.remote_user && newUser !== replaced.remote_user;
  return (
    <div className="space-y-4">
      <div role="status" className="flex items-start gap-3 rounded-lg border border-green-600/40 p-3">
        <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-green-600" aria-hidden="true" />
        <div className="space-y-1 text-sm">
          <h2 className="text-lg font-medium">Key replaced</h2>
          <p>
            {replaced.agents.length
              ? `Key replaced. These agents keep working: ${replaced.agents.join(', ')}.`
              : 'Key replaced. No agents use this key yet.'}
          </p>
        </div>
      </div>
      {userChanged && (
        <Alert variant="warning">
          <AlertTitle>The new key belongs to a different user</AlertTitle>
          <AlertDescription>
            The old key acted as {replaced.remote_user}. The new key acts as {newUser}, so these agents now see what {newUser} can see.
          </AlertDescription>
        </Alert>
      )}
      <Button variant="outline" onClick={() => navigate('/mcp/remote-sites')}>Manage remote sites</Button>
    </div>
  );
}
