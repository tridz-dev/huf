import { useCallback, useEffect, useLayoutEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { PageFrame } from '@/layouts/PageFrame';
import { useIsHufAdmin } from '@/contexts/PermissionsContext';
import { cn } from '@/lib/utils';
import { getEcosystem, type EcosystemApp } from '@/services/channels/channelsApi';
import { getGateway, type GatewayDoc } from '@/services/gatewayApi';
import { Button } from '@/components/ui/button';
import { useChannel, useChannelGateway } from '../useChannelGateway';
import { CatalogTab } from '../commerce/CatalogTab';
import { OrdersTab } from '../commerce/OrdersTab';
import { PaymentsTab } from '../commerce/PaymentsTab';
import { CommerceAutomationsTab } from '../commerce/AutomationsTab';
import { FlowsTab } from '../commerce/FlowsTab';

export const COMMERCE_TABS = [
  { key: 'catalog', label: 'Catalog' },
  { key: 'orders', label: 'Orders' },
  { key: 'payments', label: 'Payments' },
  { key: 'automations', label: 'Automations' },
  { key: 'flows', label: 'Flows' },
] as const;
type TabKey = (typeof COMMERCE_TABS)[number]['key'];
export const resolveCommerceTab = (raw?: string): TabKey => COMMERCE_TABS.find((t) => t.key === raw)?.key ?? 'catalog';

export default function CommerceSection() {
  const gw = useChannelGateway();
  const channel = useChannel();
  const isAdmin = useIsHufAdmin();
  const { tab: raw } = useParams<{ tab?: string }>();
  const tab = resolveCommerceTab(raw);
  const [gateway, setGateway] = useState<Record<string, unknown> | null>(null);
  const [gatewayError, setGatewayError] = useState(false);
  const [erpnext, setErpnext] = useState<EcosystemApp | undefined>();
  const base = gw ? `/channels/${channel}/n/${encodeURIComponent(gw)}/commerce` : '';
  const selection = useMemo(() => ({ gw, active: false, request: 0 }), [gw]);

  const reload = useCallback(async () => {
    if (!selection.active || !selection.gw) return;
    const request = ++selection.request;
    setGatewayError(false);
    const result: GatewayDoc | null = await getGateway(selection.gw).catch(() => null);
    if (!selection.active || request !== selection.request) return;
    if (result) setGateway(result as unknown as Record<string, unknown>);
    else setGatewayError(true);
  }, [selection]);

  useLayoutEffect(() => {
    selection.active = true;
    setGateway(null);
    setGatewayError(false);
    return () => {
      selection.active = false;
      selection.request += 1;
    };
  }, [selection]);

  useEffect(() => { void reload(); }, [reload]);
  useEffect(() => {
    void getEcosystem().then((r) => { if (r.ok) setErpnext(r.data.erpnext); }).catch(() => undefined);
  }, []);

  const props = { gw: gw ?? '', gateway, onSaved: () => void reload() };
  const needsGateway = gw && tab !== 'orders' && tab !== 'flows';
  return (
    <PageFrame title="Commerce">
      <div className="flex flex-col gap-4 p-5">
        <nav aria-label="Commerce tabs" className="flex gap-4 overflow-x-auto border-b border-line">
          {COMMERCE_TABS.map((t) => (
            <Link
              key={t.key}
              to={`${base}/${t.key}`}
              aria-current={t.key === tab ? 'page' : undefined}
              className={cn('whitespace-nowrap border-b-2 px-1 pb-2 text-sm', t.key === tab ? 'border-primary font-medium text-ink' : 'border-transparent text-steel hover:text-ink')}
            >
              {t.label}
            </Link>
          ))}
        </nav>
        {!gw && <p className="text-sm text-steel">Pick a gateway to see its commerce settings.</p>}
        {gw && (tab === 'orders' || tab === 'flows') && (tab === 'orders' ? <OrdersTab key={gw} gw={gw} /> : <FlowsTab key={gw} gw={gw} />)}
        {needsGateway && gatewayError && (
          <div className="flex items-center gap-3">
            <p role="alert" className="text-sm text-destructive">Could not load gateway settings.</p>
            <Button size="sm" variant="outline" onClick={() => void reload()}>Retry</Button>
          </div>
        )}
        {needsGateway && !gateway && !gatewayError && <p className="text-sm text-steel">Loading...</p>}
        {gw && gateway && tab === 'catalog' && <CatalogTab key={gw} {...props} erpnext={erpnext} isAdmin={isAdmin} />}
        {gw && gateway && tab === 'payments' && <PaymentsTab key={gw} {...props} />}
        {gw && gateway && tab === 'automations' && <CommerceAutomationsTab key={gw} {...props} />}
      </div>
    </PageFrame>
  );
}
