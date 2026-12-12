// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';
import HomeSection from './HomeSection';

const channel = vi.hoisted(() => ({ gateway: 'A' }));
vi.mock('../useChannelGateway', () => ({
  useChannelGateway: () => channel.gateway,
  useChannel: () => 'whatsapp',
}));
vi.mock('../setup/useSetupStatus', () => ({
  useSetupStatus: () => ({ loaded: true, stage: 'receiving' }),
}));
vi.mock('@/layouts/PageFrame', () => ({
  PageFrame: ({ children }: { children: ReactNode }) => children,
}));
vi.mock('../home/ChannelHome', () => ({ ChannelHome: () => null }));
vi.mock('../home/HomeDashboard', () => ({
  HomeDashboard: ({ gateway }: { gateway: string }) => <p>Dashboard {gateway}</p>,
}));
vi.mock('../setup/SetupWizard', () => ({
  SetupWizard: ({ gateway, onStepChange, onDone }: {
    gateway: string;
    onStepChange: (step: number) => void;
    onDone: () => void;
  }) => (
    <>
      <p>Wizard {gateway}</p>
      <button onClick={() => onStepChange(2)}>Next step</button>
      <button onClick={onDone}>Finish</button>
    </>
  ),
}));

describe('WhatsApp Home setup selection', () => {
  it('keeps completion on the same gateway and starts fresh on another gateway', () => {
    channel.gateway = 'A';
    const { rerender } = render(<HomeSection />);
    expect(screen.getByText('Wizard A')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Next step' }));
    expect(screen.getByText(/Setup progress: 2/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Finish' }));
    rerender(<HomeSection />);
    expect(screen.getByText('Dashboard A')).toBeInTheDocument();

    channel.gateway = 'B';
    rerender(<HomeSection />);
    expect(screen.getByText('Wizard B')).toBeInTheDocument();
    expect(screen.getByText(/Setup progress: 1/)).toBeInTheDocument();
  });
});
