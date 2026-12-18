import type { ReactNode } from 'react';

interface AdvancedByokDisclosureProps {
  /** Open by default, e.g. when the user already has a keyed provider. */
  defaultOpen?: boolean;
  children: ReactNode;
}

export function AdvancedByokDisclosure({ defaultOpen = false, children }: AdvancedByokDisclosureProps) {
  return (
    <details open={defaultOpen} className="group mt-3">
      <summary className="cursor-pointer select-none font-body text-[13px] font-medium text-steel hover:text-ink">
        Advanced: use your own API key
      </summary>
      <div className="mt-2 space-y-2">
        <p className="font-body text-xs text-steel">
          Uses your own account, key and bill with each provider. Fully supported.
        </p>
        {children}
      </div>
    </details>
  );
}
