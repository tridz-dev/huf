// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ChatShellFrame } from './ChatShellFrame';

vi.mock('@/hooks/use-mobile', () => ({ useIsMobile: () => true }));
vi.mock('@/hooks/dialog/useDialogFocus', () => ({ useDialogFocus: () => undefined }));
vi.mock('./ChatRail', () => ({ ChatRail: ({ className }: { className?: string }) => <aside data-testid="rail" className={className} /> }));

afterEach(cleanup);

describe('mobile drawer', () => {
  it('lets the rail fill the drawer instead of a fixed width', () => {
    render(<MemoryRouter><ChatShellFrame sidebarOpen onToggleSidebar={() => undefined}>x</ChatShellFrame></MemoryRouter>);
    expect(screen.getByTestId('rail').className).toBe('w-full');
  });
});
