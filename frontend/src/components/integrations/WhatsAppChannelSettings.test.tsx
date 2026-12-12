// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import type { GatewayDoc } from '@/services/gatewayApi';
import { WhatsAppChannelSettings } from './WhatsAppChannelSettings';

vi.mock('@/services/whatsappApi', () => ({ uploadPublicFile: vi.fn() }));
vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const GW = { name: 'gw-1' } as unknown as GatewayDoc;

function setup(gateway: Partial<GatewayDoc> = {}) {
  const onChange = vi.fn();
  render(<WhatsAppChannelSettings gateway={{ ...GW, ...gateway } as GatewayDoc} onChange={onChange} />);
  return onChange;
}

/** Sections are collapsed by default; open one by its title. */
function open(title: string) {
  fireEvent.click(screen.getByText(title));
}

describe('WhatsAppChannelSettings', () => {
  it('renders every section header', () => {
    setup();
    for (const t of ['Opt-out and limits', 'Replies', 'What the agent may send', 'Calls', 'Business account', 'Solutions routing']) {
      expect(screen.getByText(t)).toBeInTheDocument();
    }
  });

  it('suppress_error_reply switch sends 1 then 0', () => {
    const onChange = setup({ suppress_error_reply: 0 });
    open('Replies');
    const sw = screen.getByRole('switch', { name: /do not send an error reply/i });
    expect(sw).toHaveAttribute('aria-checked', 'false');
    fireEvent.click(sw);
    expect(onChange).toHaveBeenCalledWith({ suppress_error_reply: 1 });
  });

  it('suppress_error_reply reflects the stored value and turns off with 0', () => {
    const onChange = setup({ suppress_error_reply: 1 });
    open('Replies');
    const sw = screen.getByRole('switch', { name: /do not send an error reply/i });
    expect(sw).toHaveAttribute('aria-checked', 'true');
    fireEvent.click(sw);
    expect(onChange).toHaveBeenCalledWith({ suppress_error_reply: 0 });
  });

  it('error_reply_text may be emptied (empty string is passed through)', () => {
    const onChange = setup({ error_reply_text: 'Sorry, try later' });
    open('Replies');
    const box = screen.getByDisplayValue('Sorry, try later');
    fireEvent.change(box, { target: { value: '' } });
    expect(onChange).toHaveBeenCalledWith({ error_reply_text: '' });
  });

  it('typing indicator defaults on and toggles off', () => {
    const onChange = setup();
    open('Replies');
    const sw = screen.getByRole('switch', { name: /typing indicator/i });
    expect(sw).toHaveAttribute('aria-checked', 'true');
    fireEvent.click(sw);
    expect(onChange).toHaveBeenCalledWith({ typing_indicator: 0 });
  });

  it('numeric fields: defaults shown, empty becomes undefined, value becomes number', () => {
    const onChange = setup();
    open('Opt-out and limits');
    const limit = screen.getByDisplayValue('20');
    fireEvent.change(limit, { target: { value: '' } });
    expect(onChange).toHaveBeenLastCalledWith({ inbound_sender_limit: undefined });
    fireEvent.change(limit, { target: { value: '0' } });
    expect(onChange).toHaveBeenLastCalledWith({ inbound_sender_limit: 0 });
  });

  it('retention days empty by default and numeric when set', () => {
    const onChange = setup();
    open('Opt-out and limits');
    const days = screen.getByLabelText(/shared details retention/i);
    expect(days).toHaveValue(null);
    fireEvent.change(days, { target: { value: '30' } });
    expect(onChange).toHaveBeenCalledWith({ inbound_detail_retention_days: 30 });
  });

  it('flow CTA is disabled until a flow is set and capped at 20 chars', () => {
    setup();
    open('Opt-out and limits');
    const cta = screen.getByLabelText(/flow button label/i);
    expect(cta).toBeDisabled();
    expect(cta).toHaveAttribute('maxlength', '20');
  });

  it('flow CTA is enabled once a flow id exists', () => {
    setup({ unsupported_reply_flow: 'flow_1' });
    open('Opt-out and limits');
    expect(screen.getByLabelText(/flow button label/i)).toBeEnabled();
  });

  it('fallback template fields forward their values', () => {
    const onChange = setup();
    open('Replies');
    fireEvent.change(screen.getByPlaceholderText('e.g. follow_up'), { target: { value: 'follow_up' } });
    expect(onChange).toHaveBeenCalledWith({ fallback_template: 'follow_up' });
    fireEvent.change(screen.getByPlaceholderText('en_US'), { target: { value: 'en_GB' } });
    expect(onChange).toHaveBeenCalledWith({ fallback_template_language: 'en_GB' });
  });

  it('allow-list textarea only appears for the Allow-list scope', () => {
    setup({ agent_recipient_scope: 'Current contact' });
    open('What the agent may send');
    expect(screen.queryByText('Allowed numbers')).not.toBeInTheDocument();
  });

  it('allow-list textarea shows for the Allow-list scope', () => {
    setup({ agent_recipient_scope: 'Allow-list' });
    open('What the agent may send');
    expect(screen.getByText('Allowed numbers')).toBeInTheDocument();
  });

  it('turning template drafting off also clears auto-submit', () => {
    const onChange = setup({ agent_allow_template_management: 1, agent_auto_submit_templates: 1 });
    open('What the agent may send');
    fireEvent.click(screen.getByRole('switch', { name: /agent may draft templates/i }));
    expect(onChange).toHaveBeenCalledWith({ agent_allow_template_management: 0, agent_auto_submit_templates: 0 });
  });

  it('turning template drafting on does not touch auto-submit', () => {
    const onChange = setup({ agent_allow_template_management: 0 });
    open('What the agent may send');
    expect(screen.queryByRole('switch', { name: /without approval/i })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('switch', { name: /agent may draft templates/i }));
    expect(onChange).toHaveBeenCalledWith({ agent_allow_template_management: 1 });
  });

  it('call audio fields appear only when calling is enabled', () => {
    setup({ calling_enabled: 0 });
    open('Calls');
    expect(screen.queryByText('Greeting')).not.toBeInTheDocument();
  });

  it('call audio fields appear when calling is enabled, with Remove only for a set value', () => {
    setup({ calling_enabled: 1, call_greeting_audio: '/files/hi.ogg' });
    open('Calls');
    expect(screen.getByText('Greeting')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /remove/i })).toHaveLength(1);
    expect(screen.getByDisplayValue('60')).toBeInTheDocument();
  });

  it('solutions routing defaults to 24 hours', () => {
    setup();
    open('Solutions routing');
    expect(screen.getByDisplayValue('24')).toBeInTheDocument();
  });
});
