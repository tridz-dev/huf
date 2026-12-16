// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { SectionTabs } from './SectionTabs';


let caps: string[] = [];
vi.mock('@/contexts/PermissionsContext', () => ({
  usePermissions: () => ({ hasCapability: (c: string) => caps.includes(c), isLoading: false }),
}));

const renderAt = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <SectionTabs />
    </MemoryRouter>,
  );

describe('SectionTabs', () => {
  it('renders link tabs with the current one active', () => {
    caps = ['agent.use'];
    renderAt('/skills');
    const links = screen.getAllByRole('link').map((a) => [a.textContent, a.getAttribute('href')]);
    expect(links).toEqual([
      ['Agents', '/agents'],
      ['Skills', '/skills'],
      ['Prompts', '/prompts'],
    ]);
    expect(screen.getByRole('link', { name: 'Skills' })).toHaveAttribute('aria-current', 'page');
  });

  it('hides tabs without capability', () => {
    caps = ['flows.use'];
    renderAt('/flows');
    expect(screen.getAllByRole('link').map((a) => a.textContent)).toEqual(['Flows', 'Procedures']);
  });

  it('renders nothing on pages outside the Agents and Flows sections', () => {
    caps = ['agent.use', 'flows.use'];
    renderAt('/memory');
    expect(screen.queryByTestId('section-tabs')).toBeNull();
  });

  it('renders nothing on detail pages', () => {
    caps = ['agent.use'];
    renderAt('/agents/abc');
    expect(screen.queryByTestId('section-tabs')).toBeNull();
  });
});
