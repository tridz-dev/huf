import { Link } from 'react-router-dom';
import { KeyRound } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { usePermissions } from '@/contexts/PermissionsContext';
import { cn } from '@/lib/utils';

interface Props {
  provider?: string | null;
  className?: string;
}

export const PROVIDER_SETTINGS_ROUTE = '/providers';
export const HUF_INFERENCE_PROVIDER = 'HUF Inference';

/**
 * Actionable "add a provider key" state. Admins get a link to AI Provider
 * settings; everyone else is told to ask their admin (they cannot fix it).
 */
export function ProviderKeyNotice({ provider, className }: Props) {
  const { hasCapability } = usePermissions();
  const canManage = hasCapability('system.providers.manage');
  if (provider === HUF_INFERENCE_PROVIDER) {
    return (
      <div
        role="alert"
        data-testid="provider-key-notice"
        className={cn('flex items-start gap-3 rounded-chat-row border border-line bg-paper-deep px-3 py-2.5 text-left', className)}
      >
        <KeyRound className="mt-0.5 size-4 flex-none text-steel" aria-hidden="true" />
        <p className="min-w-0 flex-1 text-chat-ui text-ink">
          HUF Inference is disconnected.{' '}
          {canManage ? (
            <>
              Reconnect it in <Link className="underline" to={PROVIDER_SETTINGS_ROUTE}>Providers</Link>.
            </>
          ) : (
            'Ask your admin to reconnect it.'
          )}
        </p>
      </div>
    );
  }
  const name = provider ? `The AI provider ${provider}` : 'The AI provider';
  return (
    <div
      role="alert"
      data-testid="provider-key-notice"
      className={cn('flex items-start gap-3 rounded-chat-row border border-line bg-paper-deep px-3 py-2.5 text-left', className)}
    >
      <KeyRound className="mt-0.5 size-4 flex-none text-steel" aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <p className="text-chat-ui font-medium text-ink">Add a provider key to start chatting</p>
        <p className="mt-0.5 text-meta text-steel">
          {name} has no API key saved, so agents that use it cannot reply yet.
          {canManage ? '' : ' Ask your admin to add it.'}
        </p>
        {canManage && (
          <Button asChild size="sm" className="mt-2">
            <Link to={PROVIDER_SETTINGS_ROUTE}>Add a provider key</Link>
          </Button>
        )}
      </div>
    </div>
  );
}
