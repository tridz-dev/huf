import * as React from 'react';
import { vi } from 'vitest';
import { resourceCache } from '@/lib/resource-cache';
import type { PublishedCapability } from '@/services/external/capabilityApi';

/** Native <select> stand-in for the Radix Select, so tests can pick an option. */
export async function nativeSelectModule() {
  type Ctx = { value?: string; onValueChange?: (v: string) => void; label?: string };
  const C = React.createContext<Ctx>({});
  return {
    Select: ({ value, onValueChange, children }: React.PropsWithChildren<Ctx>) =>
      React.createElement(C.Provider, { value: { value, onValueChange } }, children),
    SelectTrigger: () => null,
    SelectValue: () => null,
    SelectContent: ({ children }: React.PropsWithChildren) => {
      const ctx = React.useContext(C);
      return React.createElement(
        'select',
        { 'aria-label': 'Choice', value: ctx.value ?? '', onChange: (e: React.ChangeEvent<HTMLSelectElement>) => ctx.onValueChange?.(e.target.value) },
        React.createElement('option', { value: '' }, ''),
        children,
      );
    },
    SelectItem: ({ value, children }: React.PropsWithChildren<{ value: string }>) => React.createElement('option', { value }, children),
  };
}

export const status = (over: Record<string, boolean> = {}) => ({
  enabled: true, can_manage: true, can_view_all_requests: true, ...over,
});

export const cap = (over: Partial<PublishedCapability> = {}): PublishedCapability => ({
  name: 'CAP-1', capability_key: 'orders.lookup', title: 'Order lookup', description: 'Find an order',
  enabled: 1, target_type: 'Procedure', target_name: 'Order procedure', visibility: 'Site',
  requires_approval: 'Always',
  input_schema: JSON.stringify({ type: 'object', properties: { id: {}, note: {} }, required: ['id'] }),
  output_schema: null, ...over,
});

export const resetResources = () => {
  resourceCache.clear();
  vi.clearAllMocks();
};
