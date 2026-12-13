// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest';
import { render, screen, fireEvent, act, cleanup } from '@testing-library/react';
import { SidebarProvider, Sidebar, SidebarRail, SidebarTrigger, useSidebar } from './sidebar';

// jsdom has no PointerEvent: without it clientX/pointerId are dropped from fired events.
if (typeof window.PointerEvent === 'undefined') {
  class PointerEventShim extends MouseEvent {
    pointerId: number;
    constructor(type: string, init: PointerEventInit = {}) {
      super(type, init);
      this.pointerId = init.pointerId ?? 0;
    }
  }
  (window as unknown as { PointerEvent: unknown }).PointerEvent = PointerEventShim;
}

function Probe() {
  const { open } = useSidebar();
  return <span data-testid="state">{open ? 'open' : 'closed'}</span>;
}

function setup(side: 'left' | 'right' = 'left'): void {
  localStorage.clear();
  render(
    <SidebarProvider>
      <Sidebar side={side}>
        <SidebarRail />
      </Sidebar>
      <SidebarTrigger />
      <Probe />
    </SidebarProvider>,
  );

}

const rail = () => document.querySelector('[data-sidebar="rail"]') as HTMLElement;
const state = () => screen.getByTestId('state').textContent;

describe('SidebarRail', () => {
  afterEach(() => {
    cleanup();
    document.body.style.cursor = '';
    document.body.style.userSelect = '';
    localStorage.clear();
  });

  it('drags outward to open and inward to close (left sidebar)', () => {
    setup();
    fireEvent.click(screen.getAllByRole('button', { name: /toggle sidebar/i, hidden: true })[0]);
    expect(state()).toBe('closed');
    const r = rail();
    fireEvent.pointerDown(r, { pointerId: 1, clientX: 100, button: 0 });
    expect(document.body.style.userSelect).toBe('none');
    fireEvent.pointerMove(r, { pointerId: 1, clientX: 150 });
    expect(state()).toBe('open');
    fireEvent.pointerMove(r, { pointerId: 1, clientX: 100 });
    expect(state()).toBe('closed');
    fireEvent.pointerUp(r, { pointerId: 1 });
    expect(document.body.style.cursor).toBe('');
    expect(document.body.style.userSelect).toBe('');
  });

  it('ignores moves under the threshold and a plain click toggles', () => {
    setup();
    const r = rail();
    fireEvent.pointerDown(r, { pointerId: 1, clientX: 100, button: 0 });
    fireEvent.pointerMove(r, { pointerId: 1, clientX: 120 });
    fireEvent.pointerUp(r, { pointerId: 1 });
    expect(state()).toBe('open');
    fireEvent.click(r);
    expect(state()).toBe('closed');
  });

  it('suppresses the click after a drag, then clears the flag', () => {
    vi.useFakeTimers();
    try {
      setup();
      const r = rail();
      fireEvent.pointerDown(r, { pointerId: 1, clientX: 100, button: 0 });
      fireEvent.pointerMove(r, { pointerId: 1, clientX: 40 });
      expect(state()).toBe('closed');
      fireEvent.pointerUp(r, { pointerId: 1 });
      fireEvent.click(r);
      expect(state()).toBe('closed');
      act(() => { vi.runAllTimers(); });
      fireEvent.click(r);
      expect(state()).toBe('open');
    } finally {
      vi.useRealTimers();
    }
  });

  it('inverts direction for a right sidebar and restores body styles on cancel', () => {
    setup('right');
    const r = rail();
    fireEvent.pointerDown(r, { pointerId: 1, clientX: 200, button: 0 });
    fireEvent.pointerMove(r, { pointerId: 1, clientX: 250 });
    expect(state()).toBe('closed');
    fireEvent.pointerMove(r, { pointerId: 1, clientX: 200 });
    expect(state()).toBe('open');
    fireEvent.pointerCancel(r, { pointerId: 1 });
    expect(document.body.style.userSelect).toBe('');
  });
});
