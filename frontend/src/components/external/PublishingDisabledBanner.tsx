import { PowerOff } from 'lucide-react';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';

/** Shown while the site has not switched external capability publishing on. */
export function PublishingDisabledBanner() {
  return (
    <Alert variant="warning" data-testid="publishing-disabled-banner">
      <PowerOff className="h-4 w-4" />
      <div>
        <AlertTitle>Publishing is off for this site</AlertTitle>
        <AlertDescription>
          You can prepare capabilities here, but external clients cannot discover or call them until a
          site administrator turns on the <code>huf_mcp_published_capabilities</code> site setting.
        </AlertDescription>
      </div>
    </Alert>
  );
}
