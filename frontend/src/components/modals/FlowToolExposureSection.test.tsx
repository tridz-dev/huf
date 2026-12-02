// @vitest-environment jsdom
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';

const mockCall = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));

vi.mock('@/lib/frappe-sdk', () => ({ call: mockCall }));

import {
  FlowToolExposureSection,
  buildExposurePayload,
  exposureFormFromState,
  toolNameProblem,
  type FlowToolExposure,
} from './FlowToolExposureSection';

const eligibleState: FlowToolExposure = {
  flow_id: 'flow-1',
  eligible: true,
  reasons: [],
  expose_as_tool: false,
  tool_name: null,
  tool_description: null,
  tool_requires_approval: false,
  exposed_version: null,
};

describe('toolNameProblem', () => {
  it('accepts empty (default) and valid names', () => {
    expect(toolNameProblem('')).toBeNull();
    expect(toolNameProblem('  ')).toBeNull();
    expect(toolNameProblem('lookup_order-2')).toBeNull();
  });

  it('rejects spaces, punctuation and names longer than 48 characters', () => {
    expect(toolNameProblem('bad name')).not.toBeNull();
    expect(toolNameProblem('no.dots')).not.toBeNull();
    expect(toolNameProblem('a'.repeat(49))).not.toBeNull();
    expect(toolNameProblem('a'.repeat(48))).toBeNull();
  });
});

describe('buildExposurePayload', () => {
  it('clears optional tool fields when exposure is switched off', () => {
    const payload = buildExposurePayload('flow-1', {
      exposeAsTool: false,
      toolName: 'keep_me',
      toolDescription: 'desc',
      requiresApproval: true,
    });
    expect(payload).toEqual({
      flow_id: 'flow-1',
      expose_as_tool: 0,
      tool_name: null,
      tool_description: null,
      tool_requires_approval: 0,
    });
  });

  it('trims values and sends approval only when exposed', () => {
    const payload = buildExposurePayload('flow-1', {
      exposeAsTool: true,
      toolName: '  lookup  ',
      toolDescription: ' Finds orders ',
      requiresApproval: true,
    });
    expect(payload).toMatchObject({
      expose_as_tool: 1,
      tool_name: 'lookup',
      tool_description: 'Finds orders',
      tool_requires_approval: 1,
    });
  });
});

describe('exposureFormFromState', () => {
  it('maps null server fields to empty form values', () => {
    expect(exposureFormFromState(eligibleState)).toEqual({
      exposeAsTool: false,
      toolName: '',
      toolDescription: '',
      requiresApproval: false,
    });
  });
});

describe('FlowToolExposureSection', () => {
  beforeEach(() => {
    mockCall.get.mockReset();
    mockCall.post.mockReset();
  });

  it('lists ineligibility reasons and disables turning exposure on', async () => {
    mockCall.get.mockResolvedValue({
      message: { ...eligibleState, eligible: false, reasons: ['The flow is not published.'] },
    });
    render(<FlowToolExposureSection flowId="flow-1" />);
    expect(await screen.findByText('The flow is not published.')).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: /expose as agent tool/i })).toBeDisabled();
  });

  it('saves the exposure with the server result', async () => {
    mockCall.get.mockResolvedValue({ message: eligibleState });
    mockCall.post.mockResolvedValue({
      message: { ...eligibleState, expose_as_tool: true, tool_name: 'lookup', exposed_version: 3 },
    });
    render(<FlowToolExposureSection flowId="flow-1" />);
    fireEvent.click(await screen.findByRole('switch', { name: /expose as agent tool/i }));
    fireEvent.change(screen.getByLabelText('Tool name'), { target: { value: 'lookup' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save tool settings' }));
    await waitFor(() => expect(mockCall.post).toHaveBeenCalledTimes(1));
    expect(mockCall.post.mock.calls[0][1]).toMatchObject({ flow_id: 'flow-1', expose_as_tool: 1, tool_name: 'lookup' });
    expect(await screen.findByText('Exposed at version 3')).toBeInTheDocument();
  });

  it('blocks saving an invalid tool name', async () => {
    mockCall.get.mockResolvedValue({ message: { ...eligibleState, expose_as_tool: true } });
    render(<FlowToolExposureSection flowId="flow-1" />);
    fireEvent.change(await screen.findByLabelText('Tool name'), { target: { value: 'bad name' } });
    expect(screen.getByRole('button', { name: 'Save tool settings' })).toBeDisabled();
    expect(mockCall.post).not.toHaveBeenCalled();
  });

  it('shows a read-only view without save controls for viewers', async () => {
    mockCall.get.mockResolvedValue({ message: eligibleState });
    render(<FlowToolExposureSection flowId="flow-1" canEdit={false} />);
    expect(await screen.findByRole('switch', { name: /expose as agent tool/i })).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Save tool settings' })).toBeNull();
  });

  it('shows the load error when the exposure cannot be read', async () => {
    mockCall.get.mockRejectedValue(new Error('Not permitted'));
    render(<FlowToolExposureSection flowId="flow-1" />);
    expect(await screen.findByText('Not permitted')).toBeInTheDocument();
  });
});
