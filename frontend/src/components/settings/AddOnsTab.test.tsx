// @vitest-environment jsdom
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  get: vi.fn(),
  save: vi.fn(),
}));

vi.mock('@/lib/frappe-sdk', () => ({
  call: { get: vi.fn(async () => ({ message: [] })), post: vi.fn() },
}));
vi.mock('@/services/deskAiSettingsApi', () => ({
  getDeskAiSettings: api.get,
  saveDeskAiSettings: api.save,
}));

import { AddOnsTab } from './AddOnsTab';

const settings = (allowed: string[]) => ({
  settings: {
    version: 1 as const,
    enabled: true,
    default_agent: null,
    allowed_actions: allowed,
    launcher_position: 'Bottom Right',
    launcher_style: 'Icon Only',
    voice_enabled: false,
  },
  revision: 'r1',
  cutover_status: 'Not Required',
});

describe('AddOnsTab DeskAI allowed actions', () => {
  beforeEach(() => {
    api.get.mockReset();
    api.save.mockReset();
  });

  it('toggles publish independently of draft editing', async () => {
    api.get.mockResolvedValue(settings(['studio_draft_text']));
    api.save.mockResolvedValue(settings(['studio_draft_text', 'studio_publish_page']));
    render(<AddOnsTab />);
    const publish = await screen.findByRole('switch', {
      name: 'Publish Studio page',
    });
    const draft = screen.getByRole('switch', { name: 'Edit Studio draft text' });
    expect(draft.getAttribute('aria-checked')).toBe('true');
    expect(publish.getAttribute('aria-checked')).toBe('false');
    await userEvent.click(publish);
    expect(publish.getAttribute('aria-checked')).toBe('true');
    expect(draft.getAttribute('aria-checked')).toBe('true');
    await userEvent.click(screen.getByRole('button', { name: /save/i }));
    await waitFor(() => expect(api.save).toHaveBeenCalled());
    expect(api.save.mock.calls[0][0].allowed_actions).toEqual([
      'studio_draft_text',
      'studio_publish_page',
    ]);
  });

  it('offers the new actions under a grouped publish hint and saves them', async () => {
    api.get.mockResolvedValue(settings([]));
    api.save.mockResolvedValue(settings(['desk_page_register']));
    render(<AddOnsTab />);
    const group = await screen.findByRole('group', { name: 'Publish and create' });
    expect(group.textContent).toContain('only after its own on-screen confirmation');
    for (const label of [
      'Publish Studio page',
      'Restore previous Studio revision',
      'Register Desk page',
      'Create Web Page from a template',
      'Save Report Builder report',
    ]) {
      expect(within(group).getByRole('switch', { name: label })).toBeTruthy();
    }
    expect(
      within(screen.getByRole('group', { name: 'Draft changes' })).queryByRole('switch', {
        name: 'Register Desk page',
      }),
    ).toBeNull();
    await userEvent.click(within(group).getByRole('switch', { name: 'Register Desk page' }));
    await userEvent.click(within(group).getByRole('switch', { name: 'Save Report Builder report' }));
    await userEvent.click(screen.getByRole('button', { name: /save/i }));
    await waitFor(() => expect(api.save).toHaveBeenCalled());
    expect(api.save.mock.calls[0][0].allowed_actions).toEqual([
      'desk_page_register',
      'report_builder_save',
    ]);
  });

  it('offers every draft and publish kind for Studio and website pages', async () => {
    api.get.mockResolvedValue(settings([]));
    api.save.mockResolvedValue(settings(['studio_draft_patch']));
    render(<AddOnsTab />);
    const drafts = await screen.findByRole('group', { name: 'Draft changes' });
    for (const label of [
      'Edit Studio draft layout',
      'Create website page draft',
      'Edit website page draft',
    ]) {
      await userEvent.click(within(drafts).getByRole('switch', { name: label }));
    }
    const publish = screen.getByRole('group', { name: 'Publish and create' });
    await userEvent.click(within(publish).getByRole('switch', { name: 'Publish website page' }));
    await userEvent.click(screen.getByRole('button', { name: /save/i }));
    await waitFor(() => expect(api.save).toHaveBeenCalled());
    expect(api.save.mock.calls[0][0].allowed_actions).toEqual([
      'studio_draft_patch',
      'builder_page_draft_create',
      'builder_draft_patch',
      'builder_publish_page',
    ]);
  });
});
