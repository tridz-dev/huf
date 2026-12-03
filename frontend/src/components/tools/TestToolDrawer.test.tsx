// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { TestToolDrawer } from './TestToolDrawer';

vi.mock('@/lib/frappe-sdk', () => ({ db: {} }));

describe('WhatsApp template preview', () => {
  it('reuses a removed button index and previews only nonblank suffixes', () => {
    const { container } = render(
      <TestToolDrawer
        open
        onOpenChange={vi.fn()}
        toolName="send_template"
        functionDefinition={{
          parameters: {
            properties: {
              template_name: { type: 'string' },
              parameters: { type: 'array' },
            },
          },
        }}
      />
    );
    fireEvent.change(screen.getByLabelText(/template name/i), { target: { value: 'order_update' } });
    const add = screen.getByRole('button', { name: 'Add link ending' });
    for (let index = 0; index < 10; index++) {
      fireEvent.click(add);
    }
    expect(add).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Link ending for button 10'), { target: { value: 'kept' } });
    fireEvent.click(screen.getByRole('button', { name: 'Remove link ending for button 1' }));
    expect(add).toBeEnabled();
    fireEvent.click(add);
    fireEvent.change(screen.getByLabelText('Link ending for button 1'), { target: { value: 'reused' } });
    expect(add).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: /dry run/i }));
    const preview = screen.getByText('Payload preview').parentElement?.parentElement?.querySelector('pre')
      ?? container.querySelector('pre');
    expect(preview).toBeInTheDocument();
    expect(JSON.parse(preview?.textContent ?? '')).toMatchObject({
      arguments: {
        button_params: [
          { index: 9, sub_type: 'url', text: 'kept' },
          { index: 0, sub_type: 'url', text: 'reused' },
        ],
      },
    });
  });
  it('shows the composer for the installed WhatsApp tool only on its send-template action', () => {
    const { container } = render(
      <TestToolDrawer
        open
        onOpenChange={vi.fn()}
        toolName="whatsapp"
        functionDefinition={{
          parameters: {
            properties: {
              action: { type: 'string' },
              template_name: { type: 'string' },
              language_code: { type: 'string' },
              header_params: { type: 'array' },
              button_params: { type: 'array' },
            },
            required: ['action'],
          },
        }}
      />,
    );

    fireEvent.change(screen.getByLabelText(/^action/i), { target: { value: 'send_message' } });
    expect(screen.queryByRole('button', { name: 'Add link ending' })).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/^action/i), { target: { value: 'send_template' } });
    expect(screen.getByRole('button', { name: 'Add link ending' })).toBeVisible();
    expect(screen.queryByLabelText(/^button_params/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Add parameter' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Add link ending' }));
    fireEvent.change(screen.getByLabelText('Link ending for button 1'), { target: { value: 'audit-link' } });
    fireEvent.change(screen.getByLabelText(/^template name/i), { target: { value: 'audit_order_update' } });
    fireEvent.click(screen.getByRole('button', { name: 'Dry run' }));
    expect(screen.getByText('Payload preview')).toBeVisible();
    const preview = container.querySelector('pre') ?? document.querySelector('pre');
    expect(JSON.parse(preview?.textContent ?? '').arguments).toEqual({
      action: 'send_template',
      template_name: 'audit_order_update',
      language_code: 'en_US',
      button_params: [{ index: 0, sub_type: 'url', text: 'audit-link' }],
    });
  });

});
