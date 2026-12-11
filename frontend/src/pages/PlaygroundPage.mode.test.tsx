// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { expect, it, vi } from 'vitest';

vi.mock('@/components/ui/sidebar', () => ({ useSidebar: () => ({ setOpen: vi.fn() }) }));
vi.mock('@/components/playground/DecisionPlaygroundPanel', () => ({
  DecisionPlaygroundPanel: ({ initialPolicy }: { initialPolicy?: string }) => (
    <div data-testid="decision-panel">{initialPolicy}</div>
  ),
}));
vi.mock('@/components/playground', async () => {
  const actual = await vi.importActual<typeof import('@/components/playground')>('@/components/playground');
  return {
    ...actual,
    PlaygroundShell: ({ mode, children }: { mode: string; children: React.ReactNode }) => (
      <div data-testid="shell" data-mode={mode}>
        {children}
      </div>
    ),
    PlaygroundView: () => <div data-testid="chat-view" />,
    CompareView: () => <div data-testid="compare-view" />,
    SaveTemplateDialog: () => null,
    TemplatePickerDialog: () => null,
    usePlaygroundSlot: () => ({ state: {}, draft: vi.fn() }),
  };
});
vi.mock('@/services/agentApi', () => ({ getAgents: vi.fn().mockResolvedValue([]) }));
vi.mock('@/services/providerApi', () => ({ getProviders: vi.fn().mockResolvedValue([]) }));

import { PlaygroundPage } from './PlaygroundPage';

it('opens the Decision tab and preselects the policy from the Run in Playground link', async () => {
  render(
    <MemoryRouter initialEntries={['/playground?mode=decision&policy=demo-route-ticket']}>
      <PlaygroundPage />
    </MemoryRouter>
  );
  expect(await screen.findByTestId('decision-panel')).toHaveTextContent('demo-route-ticket');
  expect(screen.getByTestId('shell')).toHaveAttribute('data-mode', 'decision');
  expect(screen.queryByTestId('chat-view')).toBeNull();
});

it('opens the default tab without a mode', async () => {
  render(
    <MemoryRouter initialEntries={['/playground']}>
      <PlaygroundPage />
    </MemoryRouter>
  );
  expect(await screen.findByTestId('chat-view')).toBeTruthy();
});
