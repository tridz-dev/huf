// @vitest-environment jsdom
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent, act, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const api = vi.hoisted(() => ({ getSetupStatus: vi.fn() }));
const list = vi.hoisted(() => ({ listChannelGateways: vi.fn() }));
vi.mock('@/services/whatsappHealthApi', async (orig) => ({ ...(await orig<object>()), ...api }));
vi.mock('@/services/channels/channelGatewaysApi', () => list);


vi.mock('./sections/HomeSection', async () => (await import('./testSectionStubs')).stubSection('Home'));
vi.mock('./sections/ActivitySection', async () => (await import('./testSectionStubs')).stubSection('Activity'));
vi.mock('./sections/AutomationsSection', async () => (await import('./testSectionStubs')).stubSection('Automations'));
vi.mock('./sections/ConnectionsSection', async () => (await import('./testSectionStubs')).stubSection('Connections'));
vi.mock('./sections/NumbersSection', async () => (await import('./testSectionStubs')).stubSection('Numbers'));
vi.mock('./sections/SettingsSection', async () => (await import('./testSectionStubs')).stubSection('Settings'));
vi.mock('./sections/AnalyticsSection', async () => (await import('./testSectionStubs')).stubSection('Analytics'));
vi.mock('./sections/CommerceSection', async () => (await import('./testSectionStubs')).stubSection('Commerce'));
vi.mock('./sections/SetupSection', () => ({ default: () => <div>setup page</div> }));
vi.mock('./sections/BroadcastsSection', async () => (await import('./testSectionStubs')).stubSection('Broadcasts'));
vi.mock('./sections/TemplatesSection', async () => (await import('./testSectionStubs')).stubSection('Templates'));


import { ChannelsRoutes } from './routes';

beforeAll(() => {
  window.matchMedia = ((q: string) => ({
    matches: false, media: q, onchange: null,
    addEventListener: () => {}, removeEventListener: () => {},
    addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
});

const setWidth = (w: number) => {
  Object.defineProperty(window, 'innerWidth', { value: w, configurable: true, writable: true });
};
const open = (url: string) =>
  render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/channels/*" element={<ChannelsRoutes />} />
      </Routes>
    </MemoryRouter>
  );

describe('ChannelsRail', () => {
  beforeEach(() => {
    localStorage.clear();
    list.listChannelGateways.mockResolvedValue({ ok: true, data: [] });
    setWidth(1280);
    api.getSetupStatus.mockResolvedValue({
      ok: true,
      data: { success: true, connector_available: true, gateways: [{ name: 'GW-1', enabled: true }] },
    });
  });

  it('renders all items, greyed channels, and marks the active one', async () => {
    open('/channels/whatsapp/n/GW-1/templates');
    for (const l of ['Home', 'Activity', 'Broadcasts', 'Templates', 'Automations', 'Connections', 'Numbers', 'Settings', 'Ask Hub', 'Back to Huf']) {
      expect(await screen.findByRole('link', { name: l })).toBeTruthy();
    }
    expect(screen.queryByText('P2')).toBeNull();
    const active = screen.getByRole('link', { name: 'Templates' });
    expect(active.className).toContain('bg-paper-deep');
    expect(active.querySelector('[data-testid="active-bar"]')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Home' }).querySelector('[data-testid="active-bar"]')).toBeNull();
    expect(screen.getByText('WhatsApp', { selector: 'div' })).toBeTruthy();
  });

  it('uses an overlay rail on mobile opened by the hamburger', async () => {
    setWidth(600);
    open('/channels/whatsapp/n/GW-1/home');
    await screen.findByRole('navigation', { name: 'Breadcrumb' });
    // useIsMobile starts false and flips in an effect, so the desktop rail can
    // still be mounted when the breadcrumb first appears; wait for it to go.
    await waitFor(() => expect(screen.queryByRole('navigation', { name: 'Channels' })).toBeNull());
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Toggle sidebar' }));
    });
    expect(screen.getByRole('navigation', { name: 'Channels' })).toBeTruthy();
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Close menu' }));
    });
    await waitFor(() => expect(screen.queryByRole('navigation', { name: 'Channels' })).toBeNull());
  });

  it('enables a channel only when it has a gateway', async () => {
    list.listChannelGateways.mockResolvedValue({
      ok: true,
      data: [{ name: 'TG-1', provider: 'Telegram', channel: 'telegram', enabled: true }],
    });
    open('/channels/whatsapp/n/GW-1/home');
    expect(await screen.findByRole('link', { name: 'Telegram' })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Slack' })).toBeNull();
    expect(screen.getByText('Slack').closest('[aria-disabled="true"]')).toBeTruthy();
    expect(screen.getByText('Teams').closest('[aria-disabled="true"]')).toBeTruthy();
  });

  it('hides Templates and Broadcasts for telegram and names the list Bots', async () => {
    list.listChannelGateways.mockResolvedValue({
      ok: true,
      data: [{ name: 'TG-1', provider: 'Telegram', channel: 'telegram', enabled: true }],
    });
    open('/channels/telegram/n/TG-1/home');
    expect(await screen.findByRole('link', { name: 'Bots' })).toBeTruthy();
    for (const l of ['Home', 'Activity', 'Automations', 'Connections', 'Settings']) {
      expect(screen.getByRole('link', { name: l })).toBeTruthy();
    }
    expect(screen.queryByRole('link', { name: 'Templates' })).toBeNull();
    expect(screen.queryByRole('link', { name: 'Broadcasts' })).toBeNull();
    expect(screen.getByText('Channels', { selector: 'span' })).toBeTruthy();
    expect(screen.getByText('Telegram', { selector: 'span' })).toBeTruthy();
  });

  it('with no number, section entries are disabled with help text; Bots keeps a non-phone icon', async () => {
    list.listChannelGateways.mockResolvedValue({ ok: true, data: [] });
    api.getSetupStatus.mockResolvedValue({ ok: true, data: { success: true, connector_available: true, gateways: [] } });
    open('/channels/whatsapp/setup');
    const home = await screen.findByTestId('rail-disabled-home');
    expect(home.getAttribute('aria-disabled')).toBe('true');
    expect(home.getAttribute('title')).toMatch(/connect your first number/i);
    expect(screen.queryByRole('link', { name: 'Home' })).toBeNull();
    expect(home.getAttribute('aria-describedby')).toBe('rail-disabled-note');
    expect(document.getElementById('rail-disabled-note')?.textContent).toMatch(/connect your first number/i);
    expect(screen.queryByRole('note')).toBeNull();
    expect(home.className).not.toMatch(/opacity-50/);
  });

  it('on the Numbers page with a number connected, asks to pick one instead of connecting the first', async () => {
    open('/channels/whatsapp/numbers');
    const note = await screen.findByText(/pick a number/i);
    expect(note.textContent).not.toMatch(/connect your first/i);
  });

  it('uses the channel icon, not the phone, for Bots', async () => {
    const { sectionsFor } = await import('./sections');
    const icon = (c: string) => sectionsFor(c).find((s) => s.key === 'numbers')!.icon;
    expect(icon('telegram')).not.toBe(icon('whatsapp'));
    expect(icon('slack')).not.toBe(icon('whatsapp'));
    const { CHANNELS } = await import('./channelsMeta');
    for (const c of CHANNELS.filter((x) => x.key !== 'slack')) expect(icon(c.key)).not.toBe(c.icon);
    expect(icon('telegram')).not.toBe(icon('teams'));
  });
});
