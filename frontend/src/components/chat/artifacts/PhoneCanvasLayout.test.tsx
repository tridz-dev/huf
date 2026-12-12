// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { PhoneCanvasLayout } from './PhoneCanvasLayout';

afterEach(cleanup);

const mount = (view: 'chat' | 'canvas', onViewChange = vi.fn(), canvas: React.ReactNode = <div>canvas body</div>) =>
  render(
    <PhoneCanvasLayout
      view={view}
      onViewChange={onViewChange}
      canvasTitle="Claim queue"
      chat={<textarea aria-label="Message" defaultValue="a long draft" />}
      canvas={canvas}
    />
  );

describe('PhoneCanvasLayout', () => {
  it('puts chat and composer before the canvas in document order', () => {
    mount('chat');
    const chat = screen.getByTestId('phone-chat-region');
    const canvas = screen.getByTestId('phone-canvas-region');
    expect(chat.compareDocumentPosition(canvas) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('shows a message-to-canvas shortcut under chat and keeps the draft mounted when switching', () => {
    const change = vi.fn();
    const { rerender } = mount('chat', change);
    expect((screen.getByLabelText('Message') as HTMLTextAreaElement).value).toBe('a long draft');
    fireEvent.click(screen.getByRole('button', { name: /Open canvas/ }));
    expect(change).toHaveBeenCalledWith('canvas');
    rerender(<PhoneCanvasLayout view="canvas" onViewChange={change} canvasTitle="x" chat={<textarea aria-label="Message" defaultValue="a long draft" />} canvas={<div>canvas body</div>} />);
    expect((screen.getByLabelText('Message') as HTMLTextAreaElement).value).toBe('a long draft');
    expect(screen.queryByRole('button', { name: /Open canvas/ })).toBeNull();
  });

  it('has a visible Chat/Canvas switch with 44px targets and a focus ring', () => {
    mount('chat');
    for (const name of ['Chat', 'Canvas']) {
      const cls = screen.getByRole('button', { name }).className;
      expect(cls).toContain('min-h-11');
      expect(cls).toContain('focus-visible:ring-2');
    }
    expect(screen.getByRole('button', { name: 'Chat' }).getAttribute('aria-pressed')).toBe('true');
  });

  it('renders only chat when no canvas item is open', () => {
    mount('chat', vi.fn(), null);
    expect(screen.queryByRole('button', { name: 'Canvas' })).toBeNull();
    expect(screen.getByLabelText('Message')).toBeTruthy();
  });
});
