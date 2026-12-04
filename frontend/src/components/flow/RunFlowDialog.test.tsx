// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ComponentProps } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { RunFlowDialog } from './RunFlowDialog';

type OnRun = ComponentProps<typeof RunFlowDialog>['onRun'];

const getFlowDefinition = vi.fn();
const getLastWebhookRequest = vi.fn();
vi.mock('@/services/trace/flowDebugApi', () => ({ getDebugSteps: vi.fn().mockResolvedValue([]), getBreakpoints: vi.fn().mockResolvedValue([]), getDebugSnapshot: vi.fn(), setBreakpoint: vi.fn(), continueFromBreakpoint: vi.fn(), rewindRun: vi.fn() }));
vi.mock('@/services/flowApi', () => ({ getFlowDefinition: (...a: unknown[]) => getFlowDefinition(...a) }));
vi.mock('@/services/flow/triggerApi', () => ({ getLastWebhookRequest: (...a: unknown[]) => getLastWebhookRequest(...a) }));

const SAMPLE = { name: 'Ada Lovelace', amount: 120 };
const definition = (nodes: unknown[]) => ({ definition_json: { nodes, contract: { input_schema: { type: 'object' } } } });
const webhook = { id: 't', type: 'trigger.webhook', config: {}, _sample: SAMPLE };

function deferLastRequest() {
  let resolve!: (value: { found: true; sample: typeof SAMPLE }) => void;
  let reject!: (error: Error) => void;
  getLastWebhookRequest.mockReturnValueOnce(new Promise((done, failed) => {
    resolve = done;
    reject = failed;
  }));
  return { resolve, reject };
}

function open(onRun = vi.fn().mockResolvedValue(undefined)) {
  render(<RunFlowDialog open flowId="flow-1" flowName="Orders" onOpenChange={() => {}} onRun={onRun} />);
  return onRun;
}

afterEach(cleanup);

beforeEach(() => {
  const store = new Map<string, string>();
  Object.defineProperty(window, 'localStorage', {
    configurable: true,
    value: { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v), removeItem: (k: string) => void store.delete(k) },
  });
  getFlowDefinition.mockReset();
  getLastWebhookRequest.mockReset();
});

describe('RunFlowDialog', () => {
  it('starts as a test run and the button says so', async () => {
    getFlowDefinition.mockResolvedValue(definition([webhook]));
    const onRun = open();
    const start = await screen.findByTestId('flow-run-start');
    await waitFor(() => expect(start).not.toBeDisabled());
    expect(start).toHaveTextContent('Run test');
    expect(screen.getByTestId('flow-run-mode-test')).toHaveAttribute('data-state', 'checked');
    expect(screen.queryByTestId('flow-run-real-warning')).toBeNull();
    fireEvent.click(start);
    await waitFor(() => expect(onRun).toHaveBeenCalledWith({ name: 'Ada Lovelace', amount: 120 }, 'test'));
  });

  it('says code steps with network access are skipped in a test run', async () => {
    getFlowDefinition.mockResolvedValue(definition([webhook]));
    open();
    await waitFor(() => expect(screen.getByTestId('flow-run-start')).not.toBeDisabled());
    expect(screen.getByTestId('flow-run-mode-test-card')).toHaveTextContent('Code steps with network access are skipped in a test run.');
    expect(screen.getByTestId('flow-run-mode-real-card')).not.toHaveTextContent('skipped in a test run');
  });

  it('switches to a real run with a plain warning and a matching button', async () => {
    getFlowDefinition.mockResolvedValue(definition([webhook]));
    const onRun = open();
    await waitFor(() => expect(screen.getByTestId('flow-run-start')).not.toBeDisabled());
    fireEvent.click(screen.getByTestId('flow-run-mode-real'));
    expect(screen.getByTestId('flow-run-real-warning')).toHaveTextContent(/emails and messages go out/);
    expect(screen.getByTestId('flow-run-start')).toHaveTextContent('Run for real');
    fireEvent.click(screen.getByTestId('flow-run-start'));
    await waitFor(() => expect(onRun).toHaveBeenCalledWith(SAMPLE, 'real'));
  });

  it('builds labelled boxes from the webhook sample and sends what is typed', async () => {
    getFlowDefinition.mockResolvedValue(definition([webhook]));
    const onRun = open();
    const amount = await screen.findByLabelText('Amount');
    expect(screen.getByLabelText('Name')).toHaveValue('Ada Lovelace');
    expect(amount).toHaveValue('120');
    fireEvent.change(amount, { target: { value: '300' } });
    fireEvent.click(screen.getByTestId('flow-run-start'));
    await waitFor(() => expect(onRun).toHaveBeenCalledWith({ name: 'Ada Lovelace', amount: 300 }, 'test'));
  });

  it('fills the boxes from the last real request and from the sample', async () => {
    getFlowDefinition.mockResolvedValue(definition([webhook]));
    getLastWebhookRequest.mockResolvedValue({ found: true, sample: { name: 'Grace Hopper', amount: 9 }, received_at: 'x' });
    open();
    await screen.findByLabelText('Amount');
    fireEvent.click(screen.getByTestId('flow-run-use-last'));
    await waitFor(() => expect(screen.getByLabelText('Name')).toHaveValue('Grace Hopper'));
    expect(screen.getByTestId('flow-run-note')).toHaveTextContent('last request');
    fireEvent.click(screen.getByTestId('flow-run-use-sample'));
    await waitFor(() => expect(screen.getByLabelText('Name')).toHaveValue('Ada Lovelace'));
  });

  it('keeps a newer form edit when the last request arrives late', async () => {
    getFlowDefinition.mockResolvedValue(definition([webhook]));
    const request = deferLastRequest();
    open();
    const amount = await screen.findByLabelText('Amount');
    fireEvent.click(screen.getByTestId('flow-run-use-last'));
    fireEvent.change(amount, { target: { value: '300' } });

    await act(async () => request.resolve({ found: true, sample: SAMPLE }));

    expect(amount).toHaveValue('300');
    expect(screen.queryByTestId('flow-run-note')).toBeNull();
  });

  it('ignores a last request from a previous dialog session for the same flow', async () => {
    getFlowDefinition.mockResolvedValue(definition([webhook]));
    const request = deferLastRequest();
    const props = { flowId: 'flow-1', flowName: 'Orders', onOpenChange: vi.fn(), onRun: vi.fn() };
    const { rerender } = render(<RunFlowDialog {...props} open />);
    await screen.findByLabelText('Amount');
    fireEvent.click(screen.getByTestId('flow-run-use-last'));
    rerender(<RunFlowDialog {...props} open={false} />);
    rerender(<RunFlowDialog {...props} open />);
    await screen.findByLabelText('Amount');

    await act(async () => request.resolve({ found: true, sample: { ...SAMPLE, amount: 99 } }));

    expect(screen.getByLabelText('Amount')).toHaveValue('120');
    expect(screen.queryByTestId('flow-run-note')).toBeNull();
  });

  it('keeps the newer request result and note when an earlier request fails', async () => {
    getFlowDefinition.mockResolvedValue(definition([webhook]));
    const previous = deferLastRequest();
    const current = deferLastRequest();
    open();
    await screen.findByLabelText('Amount');
    const useLast = screen.getByTestId('flow-run-use-last');
    fireEvent.click(useLast);
    fireEvent.click(useLast);
    await act(async () => current.resolve({ found: true, sample: { ...SAMPLE, amount: 99 } }));
    await act(async () => previous.reject(new Error('Earlier request failed')));

    expect(screen.getByLabelText('Amount')).toHaveValue('99');
    expect(screen.getByTestId('flow-run-note')).toHaveTextContent('Filled in with the last request');
  });

  it('reports a failure for the current last request', async () => {
    getFlowDefinition.mockResolvedValue(definition([webhook]));
    const request = deferLastRequest();
    open();
    await screen.findByLabelText('Amount');
    fireEvent.click(screen.getByTestId('flow-run-use-last'));

    await act(async () => request.reject(new Error('Request failed')));

    expect(screen.getByTestId('flow-run-note')).toHaveTextContent('Could not load the last request');
  });

  it('offers plain JSON when the flow does not declare its fields, and blocks Run on invalid JSON', async () => {
    getFlowDefinition.mockResolvedValue(definition([{ id: 't', type: 'trigger.schedule', config: {} }]));
    open();
    expect(screen.queryByTestId('flow-json-run-payload-input')).toBeNull(); // raw JSON is not shown until asked for
    fireEvent.click(await screen.findByTestId('flow-run-advanced'));
    const box = await screen.findByTestId('flow-json-run-payload-input');
    expect(screen.queryByTestId('flow-run-use-last')).toBeNull();
    fireEvent.change(box, { target: { value: '{"a": ' } });
    expect(screen.getByTestId('flow-run-start')).toBeDisabled();
    expect(screen.getByTestId('flow-json-run-payload-error')).toBeInTheDocument();
    fireEvent.change(box, { target: { value: '{"a": 1}' } });
    expect(screen.getByTestId('flow-run-start')).not.toBeDisabled();
  });

  it('says so when the text is valid JSON but not an object', async () => {
    getFlowDefinition.mockResolvedValue(definition([{ id: 't', type: 'trigger.schedule', config: {} }]));
    open();
    fireEvent.click(await screen.findByTestId('flow-run-advanced'));
    const box = await screen.findByTestId('flow-json-run-payload-input');
    fireEvent.change(box, { target: { value: '[1, 2]' } });
    expect(screen.getByTestId('flow-run-payload-error')).toHaveTextContent('JSON object');
    expect(screen.getByTestId('flow-run-start')).toBeDisabled();
  });

  it('keeps the form and the JSON in step', async () => {
    getFlowDefinition.mockResolvedValue(definition([webhook]));
    open();
    await screen.findByLabelText('Amount');
    fireEvent.click(screen.getByTestId('flow-json-run-payload-toggle'));
    const box = await screen.findByTestId('flow-json-run-payload-input');
    expect((box as HTMLTextAreaElement).value).toContain('"amount": 120');
    fireEvent.change(box, { target: { value: '{"name": "Grace", "amount": 5}' } });
    fireEvent.click(screen.getByTestId('flow-json-run-payload-toggle'));
    expect(await screen.findByLabelText('Name')).toHaveValue('Grace');
  });

  it('opens the inspector when a test run reports its run id, and closes as before otherwise', async () => {
    getFlowDefinition.mockResolvedValue(definition([webhook]));
    const onOpenChange = vi.fn();
    const onRun = vi.fn().mockResolvedValue({ flowRunId: 'run-9' });
    render(<RunFlowDialog open flowId="flow-1" onOpenChange={onOpenChange} onRun={onRun} />);
    const start = await screen.findByTestId('flow-run-start');
    await waitFor(() => expect(start).not.toBeDisabled());
    fireEvent.click(start);
    expect(await screen.findByTestId('variable-inspector')).toBeTruthy();
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
  });

  it('closes without an inspector when no run id is reported', async () => {
    getFlowDefinition.mockResolvedValue(definition([webhook]));
    const onOpenChange = vi.fn();
    render(<RunFlowDialog open flowId="flow-1" onOpenChange={onOpenChange} onRun={vi.fn().mockResolvedValue(undefined)} />);
    const start = await screen.findByTestId('flow-run-start');
    await waitFor(() => expect(start).not.toBeDisabled());
    fireEvent.click(start);
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(screen.queryByTestId('variable-inspector')).toBeNull();
  });
});

describe('RunFlowDialog after submit', () => {
  const renderOpen = (onRun: OnRun) => {
    getFlowDefinition.mockResolvedValue(definition([webhook]));
    const onOpenChange = vi.fn();
    render(<RunFlowDialog open flowId="flow-1" flowName="Orders" onOpenChange={onOpenChange} onRun={onRun} />);
    return onOpenChange;
  };

  it('closes the run dialog when the run id is reported and opens the inspector', async () => {
    renderOpen(vi.fn<OnRun>().mockResolvedValue({ flowRunId: 'run-9' }));
    const start = await screen.findByTestId('flow-run-start');
    await waitFor(() => expect(start).not.toBeDisabled());
    fireEvent.click(start);
    await waitFor(() => expect(screen.queryByTestId('flow-run-dialog')).toBeNull());
    expect(await screen.findByTestId('variable-inspector')).toBeTruthy();
  });

  it('stays open and shows the problem when the run could not start', async () => {
    const onOpenChange = renderOpen(vi.fn<OnRun>().mockRejectedValue(new Error('Flow is disabled.')));
    const start = await screen.findByTestId('flow-run-start');
    await waitFor(() => expect(start).not.toBeDisabled());
    fireEvent.click(start);
    expect(await screen.findByTestId('flow-run-note')).toHaveTextContent('Flow is disabled.');
    expect(screen.getByTestId('flow-run-dialog')).toBeTruthy();
    expect(screen.queryByTestId('variable-inspector')).toBeNull();
    expect(onOpenChange).not.toHaveBeenCalled();
  });
});
