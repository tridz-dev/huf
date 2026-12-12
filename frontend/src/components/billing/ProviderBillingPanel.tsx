import { useIsHufAdmin } from '@/contexts/PermissionsContext';
import { BillingAccountSection } from './BillingAccountSection';
import { ProviderPricingAgreement } from './ProviderPricingAgreement';

/** Pricing agreement and billing account for a saved provider. Administrators only. */
export function ProviderBillingPanel({ provider }: { provider: string }) {
  if (!useIsHufAdmin()) return null;
  return (
    <div className="space-y-4">
      <ProviderPricingAgreement provider={provider} />
      <BillingAccountSection provider={provider} />
    </div>
  );
}
