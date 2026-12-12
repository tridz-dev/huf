// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { listDecisionModels, runDecision } from '@/services/decision/decisionApi';
import { db } from '@/lib/frappe-sdk';
import { DecisionCompareView } from './DecisionCompareView';

const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }));
vi.mock('sonner', () => ({ toast }));
vi.mock('@/services/decision/decisionApi', () => ({ listDecisionModels: vi.fn(), runDecision: vi.fn() }));
vi.mock('@/lib/frappe-sdk', () => ({ db: { getDocList: vi.fn() } }));

const STATE_PLACEHOLDER = '{"request": "..."}';
const models = [
  { name: 'm1', display_name: 'Model 1', enabled: 1 },
  { name: 'm2', display_name: 'Model 2', enabled: 1 },
];

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(listDecisionModels).mockResolvedValue(models as never);
  vi.mocked(db.getDocList).mockResolvedValue([{ name: 'pol-1', policy_name: 'Triage' }] as never);
  vi.mocked(runDecision).mockReset();
});

/** Opens the Models tab (no deployment picking needed) and waits for the policy to preselect. */
async function ready() {
  render(<DecisionCompareView running={false} />);
  fireEvent.mouseDown(await screen.findByRole('tab', { name: 'Models' }), { button: 0 });
  await waitFor(() => expect(screen.getByRole('combobox', { name: 'Policy' })).toHaveTextContent('Triage'));
}
const setState = (value: string) =>
  fireEvent.change(screen.getByPlaceholderText(STATE_PLACEHOLDER), { target: { value } });
const compare = () => fireEvent.click(screen.getByRole('button', { name: 'Compare' }));

describe('state validation', () => {
  it.each([['empty', ''], ['whitespace', '   \n '], ['empty object', '{}'], ['null', 'null']])(
    'blocks a run on %s state with the alert and a toast',
    async (_name, value) => {
      await ready();
      setState(value);
      compare();
      expect(runDecision).not.toHaveBeenCalled();
      expect(screen.getByRole('alert')).toHaveTextContent('Add a state first');
      expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('Add a state first'));
    },
  );

  it('clears the state alert as soon as the user edits the state', async () => {
    await ready();
    setState('{}');
    compare();
    expect(screen.getByRole('alert')).toBeVisible();
    setState('{"a":1}');
    expect(screen.queryByRole('alert')).toBeNull();
  });

  // Known gap: handleCompare only rejects an empty state, so malformed JSON is sent to the server.
  // Strict expected-fail: flips to a hard failure the day a JSON check is added (then drop `.fails`).
  it.fails('blocks malformed JSON state before calling the server', async () => {
    await ready();
    setState('{not json');
    compare();
    expect(runDecision).not.toHaveBeenCalled();
    expect(screen.getByRole('alert')).toBeVisible();
  });

  it('flags a state larger than the model limit', async () => {
    vi.mocked(listDecisionModels).mockResolvedValue([
      { name: 'm1', display_name: 'Model 1', enabled: 1, state_limit: 10 },
    ] as never);
    await ready();
    setState('{"request":"far too long for ten bytes"}');
    expect(screen.getByText(/State exceeds model limit by \d+ bytes/)).toBeVisible();
  });
});

describe('failed runs', () => {
  it('shows an error in each column when both runs reject, and no metrics table', async () => {
    vi.mocked(runDecision)
      .mockRejectedValueOnce(new Error('left down'))
      .mockRejectedValueOnce(new Error('right down'));
    await ready();
    setState('{"request":"hi"}');
    compare();
    expect(await screen.findByText(/left down/)).toBeVisible();
    expect(screen.getByText(/right down/)).toBeVisible();
    expect(screen.queryByText('Metrics Comparison')).toBeNull();
    expect(screen.queryByText('Waiting for comparison')).toBeNull();
    // The button is usable again after the failure.
    expect(screen.getByRole('button', { name: 'Compare' })).toBeEnabled();
  });

  it('renders a non-success status as a destructive column without hiding the other side', async () => {
    vi.mocked(runDecision)
      .mockResolvedValueOnce({ status: 'error', response: { answers: {}, error_code: 'POLICY_INVALID' } } as never)
      .mockResolvedValueOnce({ status: 'success', response: null } as never);
    await ready();
    setState('{"request":"hi"}');
    compare();
    expect(await screen.findByText('Error: POLICY_INVALID')).toBeVisible();
    expect(screen.getByText('success')).toBeVisible();
  });

  it('clears the previous results when comparing again', async () => {
    vi.mocked(runDecision)
      .mockRejectedValueOnce(new Error('first-left'))
      .mockRejectedValueOnce(new Error('first-right'))
      .mockRejectedValueOnce(new Error('second-left'))
      .mockRejectedValueOnce(new Error('second-right'));
    await ready();
    setState('{"request":"hi"}');
    compare();
    await screen.findByText(/first-left/);
    compare();
    expect(await screen.findByText(/second-left/)).toBeVisible();
    expect(screen.queryByText(/first-left/)).toBeNull();
  });

  it('disables the button while the parent says a run is in progress', async () => {
    render(<DecisionCompareView running />);
    expect(await screen.findByRole('button', { name: 'Comparing' })).toBeDisabled();
  });
});

describe('loading failures', () => {
  it('toasts and shows the empty state when the model list fails to load', async () => {
    vi.mocked(listDecisionModels).mockRejectedValue(new Error('models 500'));
    render(<DecisionCompareView running={false} />);
    expect(await screen.findByText('No decision models available')).toBeVisible();
    expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/Failed to load decision models.*models 500/));
  });

  it('shows the empty state when there are no decision models', async () => {
    vi.mocked(listDecisionModels).mockResolvedValue([] as never);
    render(<DecisionCompareView running={false} />);
    expect(await screen.findByText('No decision models available')).toBeVisible();
    expect(toast.error).not.toHaveBeenCalled();
  });

  it('toasts when policies fail to load and refuses to run without one', async () => {
    vi.mocked(db.getDocList).mockRejectedValue(new Error('policies 403'));
    render(<DecisionCompareView running={false} />);
    fireEvent.mouseDown(await screen.findByRole('tab', { name: 'Models' }), { button: 0 });
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/Failed to load decision policies.*policies 403/)),
    );
    expect(screen.getByText('No published policies yet. Publish one first.')).toBeVisible();
    setState('{"request":"hi"}');
    compare();
    expect(toast.error).toHaveBeenCalledWith('Select a policy to run');
    expect(runDecision).not.toHaveBeenCalled();
  });

  it('asks for a model and two deployments in the default deployments mode', async () => {
    render(<DecisionCompareView running={false} />);
    await waitFor(() => expect(screen.getByRole('combobox', { name: 'Policy' })).toHaveTextContent('Triage'));
    setState('{"request":"hi"}');
    compare();
    expect(toast.error).toHaveBeenCalledWith('Select a model and two deployments');
    expect(runDecision).not.toHaveBeenCalled();
  });
});

describe('candidates', () => {
  it('rejects a blank candidate id', async () => {
    await ready();
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    expect(toast.error).toHaveBeenCalledWith('Enter a candidate ID');
    expect(screen.queryByRole('button', { name: 'Remove' })).toBeNull();
  });

  it('sends added candidates to both runs and stops sending a removed one', async () => {
    vi.mocked(runDecision).mockResolvedValue({ status: 'success', response: null } as never);
    await ready();
    const input = screen.getByPlaceholderText('Candidate ID');
    for (const id of ['c1', 'c2']) {
      fireEvent.change(input, { target: { value: id } });
      fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    }
    fireEvent.click(screen.getAllByRole('button', { name: 'Remove' })[0]);
    setState('{"request":"hi"}');
    compare();
    await waitFor(() => expect(runDecision).toHaveBeenCalledTimes(2));
    for (const [params] of vi.mocked(runDecision).mock.calls) {
      expect(params).toMatchObject({ origin_type: 'Playground', candidates: [{ id: 'c2', description: '' }] });
    }
  });

  it('omits the candidates key when none were added', async () => {
    vi.mocked(runDecision).mockResolvedValue({ status: 'success', response: null } as never);
    await ready();
    setState('{"request":"hi"}');
    compare();
    await waitFor(() => expect(runDecision).toHaveBeenCalledTimes(2));
    expect(vi.mocked(runDecision).mock.calls[0][0].candidates).toBeUndefined();
  });
});
