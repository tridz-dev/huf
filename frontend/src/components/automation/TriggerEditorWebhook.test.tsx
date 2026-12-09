// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { TriggerEditor } from './TriggerEditor';

vi.mock('@/services/automationApi', () => ({ listEventAliases: async () => [] }));
vi.mock('@/services/agentApi', () => ({ getDocTypes: async () => [] }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

describe('TriggerEditor webhook settings', () => {
  it('shows slug, methods, auth mode and response mode for a saved webhook trigger', () => {
    render(
      <TriggerEditor
        trigger={{
          trigger_type: 'Webhook',
          webhook_slug: 'my-slug',
          allowed_methods: 'PUT',
          auth_mode: 'Bearer Token',
          response_mode: 'Async',
        }}
        onChange={vi.fn()} permissions={{ canEdit: true }}
        permissions={{ canEdit: true }}
      />
    );
    expect(screen.getByDisplayValue(/slug=my-slug/)).toBeTruthy();
    const box = screen.getByTestId('webhook-settings');
    expect(box.textContent).toContain('PUT');
    expect(box.textContent).toContain('Bearer Token');
    expect(box.textContent).toContain('Async');
  });

  it('shows the save hint when there is no slug yet', () => {
    render(<TriggerEditor trigger={{ trigger_type: 'Webhook' }} onChange={vi.fn()} permissions={{ canEdit: true }} permissions={{ canEdit: true }} />);
    expect(screen.getByText(/Save this automation to generate/)).toBeTruthy();
    expect(screen.queryByTestId('webhook-settings')).toBeNull();
  });
});
