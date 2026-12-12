// @vitest-environment jsdom
import { act, fireEvent, render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { getGateway, updateGateway, type GatewayDoc } from '@/services/gatewayApi';
import CommerceSection from './CommerceSection';

const selection = vi.hoisted(() => ({ gateway: 'A' as string | null, tab: 'catalog' }));
vi.mock('../useChannelGateway', () => ({
  useChannelGateway: () => selection.gateway,
  useChannel: () => 'whatsapp',
}));
vi.mock('react-router-dom', async (original) => ({
  ...(await original<typeof import('react-router-dom')>()),
  useParams: () => ({ tab: selection.tab }),
}));
vi.mock('@/layouts/PageFrame', () => ({ PageFrame: ({ children }: { children: ReactNode }) => children }));
vi.mock('@/contexts/PermissionsContext', () => ({ useIsHufAdmin: () => true }));
vi.mock('@/services/gatewayApi', () => ({ getGateway: vi.fn(), updateGateway: vi.fn() }));
vi.mock('@/services/channels/channelsApi', () => ({
  getEcosystem: vi.fn().mockResolvedValue({ ok: false, error: 'Unavailable' }),
}));
vi.mock('../commerce/OrdersTab', () => ({ OrdersTab: ({ gw }: { gw: string }) => <p>Orders for {gw}</p> }));
vi.mock('../commerce/FlowsTab', () => ({ FlowsTab: ({ gw }: { gw: string }) => <p>Flows for {gw}</p> }));
vi.mock('../commerce/PaymentsTab', () => ({ PaymentsTab: () => null }));
vi.mock('../commerce/AutomationsTab', () => ({ CommerceAutomationsTab: () => null }));
vi.mock('../commerce/CatalogTab', () => ({
  CatalogTab: ({ gw, gateway, onSaved }: {
    gw: string;
    gateway: Record<string, unknown>;
    onSaved: () => void;
  }) => (
    <>
      <p>Catalog {String(gateway.catalog_id)}</p>
      <button onClick={() => { void updateGateway(gw, {}).then(onSaved); }}>Save catalog</button>
    </>
  ),
}));

function gateway(name: string, catalogId: string): GatewayDoc & { catalog_id: string } {
  return {
    name,
    gateway_name: name,
    provider: 'WhatsApp',
    is_enabled: 1,
    direct_policy: 'Pairing',
    catalog_id: catalogId,
  };
}
const section = () => <MemoryRouter><CommerceSection /></MemoryRouter>;

beforeEach(() => {
  vi.mocked(getGateway).mockReset();
  vi.mocked(updateGateway).mockReset();
  selection.gateway = 'A';
  selection.tab = 'catalog';
});

describe('Commerce gateway selection', () => {
  it('ignores a gateway lookup that finishes after the selection changes', async () => {
    let finishPrevious!: (value: GatewayDoc) => void;
    vi.mocked(getGateway)
      .mockImplementationOnce(() => new Promise((resolve) => { finishPrevious = resolve; }))
      .mockResolvedValueOnce(gateway('B', 'current'));
    const { rerender } = render(section());
    selection.gateway = 'B';
    rerender(section());
    await screen.findByText('Catalog current');

    await act(async () => finishPrevious(gateway('A', 'previous')));

    expect(screen.getByText('Catalog current')).toBeInTheDocument();
    expect(screen.queryByText('Catalog previous')).not.toBeInTheDocument();
  });

  it('ignores the first lookup after clearing and reselecting the same gateway', async () => {
    let finishFirst!: (value: GatewayDoc) => void;
    vi.mocked(getGateway)
      .mockImplementationOnce(() => new Promise((resolve) => { finishFirst = resolve; }))
      .mockResolvedValueOnce(gateway('A', 'current'));
    const { rerender } = render(section());

    selection.gateway = null;
    rerender(section());
    expect(screen.getByText('Pick a gateway to see its commerce settings.')).toBeInTheDocument();
    expect(getGateway).toHaveBeenCalledTimes(1);

    selection.gateway = 'A';
    rerender(section());
    await screen.findByText('Catalog current');
    await act(async () => finishFirst(gateway('A', 'previous')));

    expect(getGateway).toHaveBeenCalledTimes(2);
    expect(screen.getByText('Catalog current')).toBeInTheDocument();
    expect(screen.queryByText('Catalog previous')).not.toBeInTheDocument();
  });

  it('ignores an obsolete save callback and reloads metadata after a current save', async () => {
    let finishPreviousSave!: (value: GatewayDoc) => void;
    vi.mocked(updateGateway)
      .mockImplementationOnce(() => new Promise((resolve) => { finishPreviousSave = resolve; }))
      .mockResolvedValueOnce(gateway('B', 'updated'));
    vi.mocked(getGateway)
      .mockResolvedValueOnce(gateway('A', 'previous'))
      .mockResolvedValueOnce(gateway('B', 'current'))
      .mockResolvedValueOnce(gateway('B', 'updated'));
    const { rerender } = render(section());
    await screen.findByText('Catalog previous');
    fireEvent.click(screen.getByRole('button', { name: 'Save catalog' }));
    selection.gateway = 'B';
    rerender(section());
    await screen.findByText('Catalog current');

    await act(async () => finishPreviousSave(gateway('A', 'previous')));

    expect(getGateway).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole('button', { name: 'Save catalog' }));
    expect(await screen.findByText('Catalog updated')).toBeInTheDocument();
    expect(getGateway).toHaveBeenLastCalledWith('B');
  });

  it('offers retry after a lookup error and keeps order and flow tabs available', async () => {
    vi.mocked(getGateway)
      .mockRejectedValueOnce(new Error('Lookup failed'))
      .mockResolvedValueOnce(gateway('A', 'recovered'));
    const { rerender } = render(section());
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load gateway settings.');
    selection.tab = 'orders';
    rerender(section());
    expect(screen.getByText('Orders for A')).toBeInTheDocument();
    selection.tab = 'flows';
    rerender(section());
    expect(screen.getByText('Flows for A')).toBeInTheDocument();
    selection.tab = 'catalog';
    rerender(section());
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('Catalog recovered')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
