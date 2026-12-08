// @vitest-environment jsdom
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AgentTryPanel, toolCallFailed, toolCallPending } from './AgentTryPanel';

const { run } = vi.hoisted(() => ({ run: vi.fn() }));
vi.mock('@/services/agentForm/agentFormApi', () => ({
  runAgentDraftTest: run,
  isEndpointUnavailable: (e: unknown) => (e as { unavailable?: boolean })?.unavailable === true,
}));

describe('AgentTryPanel', () => {
  it('is disabled with an explanation before the agent exists', () => {
    render(<AgentTryPanel agentName={undefined} getDraftOverrides={() => ({})} />);
    expect(screen.getByTestId('try-disabled')).toHaveTextContent('Create the agent first');
  });
  it('sends draft overrides and shows inspector + run link', async () => {
    run.mockResolvedValue({ success: true, response: 'Hello', agent_run_id: 'RUN-1', tool_calls: [{ tool: 'lookup' }], latency_ms: 1800, tokens: { total: 412 } });
    render(<AgentTryPanel agentName="A" chatEnabled={false} getDraftOverrides={() => ({ instructions: 'draft' })} starters={['Hi there']} />);
    expect(screen.getByText(/Chat in HUF is off/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Hi there' }));
    expect(run).toHaveBeenCalledWith('A', 'Hi there', { instructions: 'draft' });
    expect(await screen.findByText('Hello')).toBeInTheDocument();
    expect(screen.getByText('1.8s')).toBeInTheDocument();
    expect(screen.getByText('412 tokens')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'View run details' })).toHaveAttribute('href', '/executions/RUN-1');
  });
  it('maps a missing-key error to a friendly message with a Providers link and no coaching banner', async () => {
    run.mockResolvedValue({ success: false, response: null, error: 'Password not found for AI Provider AWS Bedrock api_key', agent_run_id: null, tool_calls: [], latency_ms: 5 });
    render(<AgentTryPanel agentName="A" getDraftOverrides={() => ({})} starters={['Hi']} renderBanner={(l) => (l && !l.errored ? <p>banner</p> : null)} />);
    await userEvent.click(screen.getByRole('button', { name: 'Hi' }));
    expect((await screen.findAllByText(/has no API key/)).length).toBeGreaterThan(0);
    expect(screen.getAllByRole('link', { name: 'Providers' })[0]).toHaveAttribute('href', '/huf/providers');
    expect(screen.queryByText(/Password not found/)).toBeNull();
    expect(screen.queryByText('banner')).toBeNull();
  });
  it('degrades gracefully when the endpoint is missing', async () => {
    run.mockRejectedValue({ unavailable: true });
    render(<AgentTryPanel agentName="A" getDraftOverrides={() => ({})} starters={['Hi']} />);
    await userEvent.click(screen.getByRole('button', { name: 'Hi' }));
    expect((await screen.findAllByText(/Draft testing is unavailable/))[0]).toBeInTheDocument();
  });
  it('hides the run details link when agent_run_id is null', async () => {
    run.mockResolvedValue({ success: true, response: 'Hi', agent_run_id: null, tool_calls: [], latency_ms: 1 });
    render(<AgentTryPanel agentName="A" getDraftOverrides={() => ({})} starters={['Go']} />);
    await userEvent.click(screen.getByRole('button', { name: 'Go' }));
    await screen.findByText('Hi');
    expect(screen.queryByRole('link', { name: 'View run details' })).toBeNull();
  });
  it('shows the server error text for a 429', async () => {
    run.mockRejectedValue({ httpStatus: 429, _server_messages: JSON.stringify([JSON.stringify({ message: 'Too many draft tests' })]) });
    render(<AgentTryPanel agentName="A" getDraftOverrides={() => ({})} starters={['Go']} />);
    await userEvent.click(screen.getByRole('button', { name: 'Go' }));
    expect((await screen.findAllByText(/Too many draft tests/))[0]).toBeInTheDocument();
    expect(screen.queryByText(/Could not run the test/)).toBeNull();
  });
  it.each([
    [{ success: false, error: 'nope' }],
    ['{"isError":true}'],
  ])('flags a Completed tool call whose result is a failure', (tool_result) => {
    expect(toolCallFailed({ status: 'Completed', error_message: null, tool_result })).toBe(true);
  });
  it('treats an approval-parked call as pending, not failed', () => {
    const c = { status: 'Started', tool_result: { approval_required: true } };
    expect(toolCallFailed(c)).toBe(false);
    expect(toolCallPending(c)).toBe(true);
    expect(toolCallPending({ status: 'Completed', tool_result: { success: true } })).toBe(false);
  });
  it('treats the Awaiting Approval status as pending, not failed', () => {
    const c = { status: 'Awaiting Approval', tool_result: { message: 'needs approval' } };
    expect(toolCallPending(c)).toBe(true);
    expect(toolCallFailed(c)).toBe(false);
  });
  it('a denied approval (Failed or error_message) stays failed even if approval_required is still set', () => {
    const denied = { status: 'Failed', error_message: 'Denied', tool_result: { approval_required: true } };
    expect(toolCallPending(denied)).toBe(false);
    expect(toolCallFailed(denied)).toBe(true);
    expect(toolCallFailed({ status: 'Started', error_message: 'Expired', tool_result: { approval_required: true } })).toBe(true);
  });
  it('treats a confirmation-gate payload (JSON string) as pending', () => {
    const c = { status: 'Completed', tool_result: '{"type":"confirmation_request","state":"pending","requires_confirmation":true,"denied":true}' };
    expect(toolCallPending(c)).toBe(true);
    expect(toolCallFailed(c)).toBe(false);
    expect(toolCallPending({ status: 'Completed', tool_result: '{"type":"confirmation_request","state":"executed"}' })).toBe(false);
  });
  it('does not flag a successful tool call', () => {
    expect(toolCallFailed({ status: 'Completed', tool_result: { success: true } })).toBe(false);
  });
});
