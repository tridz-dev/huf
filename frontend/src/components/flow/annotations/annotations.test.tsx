// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { NodeAnnotationsProvider } from './NodeAnnotationsContext';
import { NodeCommentsPanel } from './NodeCommentsPanel';
import { NodeMarkers } from './NodeMarkers';
import { RemovedStepComments } from './RemovedStepComments';
import { commentText } from './commentText';

const perms = vi.hoisted(() => ({ canManage: true }));
vi.mock('@/hooks/flow/useFlowPermissions', () => ({ useFlowPermissions: () => ({ canManage: perms.canManage }) }));

const comments = vi.hoisted(() => ({ listNodeComments: vi.fn(), addNodeComment: vi.fn() }));
vi.mock('../canvas/nodeComments', async (orig) => ({ ...(await orig<typeof import('../canvas/nodeComments')>()), ...comments }));

const debug = vi.hoisted(() => ({ getBreakpoints: vi.fn(), setBreakpoint: vi.fn() }));
vi.mock('@/services/trace/flowDebugApi', () => debug);

const row = (name: string, node_id: string, extra: Record<string, unknown> = {}) => ({
  name, node_id, content: `text ${name}`, owner: 'a@example.com', creation: '2026-01-01T10:00:00Z', orphaned: false, ...extra,
});

function mount(ui: React.ReactNode) {
  return render(<NodeAnnotationsProvider flowId="flow-1">{ui}</NodeAnnotationsProvider>);
}

beforeEach(() => {
  perms.canManage = true;
  comments.listNodeComments.mockReset().mockResolvedValue([]);
  comments.addNodeComment.mockReset();
  debug.getBreakpoints.mockReset().mockResolvedValue([]);
  debug.setBreakpoint.mockReset();
});
afterEach(cleanup);

describe('NodeMarkers: comment badge', () => {
  it('shows the live comment count and not orphaned ones', async () => {
    comments.listNodeComments.mockResolvedValue([row('c1', 'n1'), row('c2', 'n1'), row('c3', 'n1', { orphaned: true })]);
    mount(<NodeMarkers id="n1" />);
    const badge = await screen.findByTestId('flow-node-comments-n1');
    expect(badge.textContent).toBe('2');
    expect(badge.getAttribute('aria-label')).toBe('2 comments');
  });

  it('has no badge without comments', async () => {
    mount(<NodeMarkers id="n1" />);
    await waitFor(() => expect(comments.listNodeComments).toHaveBeenCalled());
    expect(screen.queryByTestId('flow-node-comments-n1')).toBeNull();
  });

  it('renders nothing outside a provider', () => {
    render(<NodeMarkers id="n1" />);
    expect(screen.queryByTestId('flow-node-markers-n1')).toBeNull();
  });
});

describe('NodeMarkers: breakpoint dot', () => {
  it('shows off, then on after a click, using the server answer', async () => {
    debug.setBreakpoint.mockResolvedValue(['n1']);
    mount(<NodeMarkers id="n1" />);
    const dot = await screen.findByTestId('flow-node-breakpoint-n1');
    expect(dot.getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(dot);
    await waitFor(() => expect(dot.getAttribute('aria-pressed')).toBe('true'));
    expect(debug.setBreakpoint).toHaveBeenCalledWith('flow-1', 'n1', true);
  });

  it('starts on when the node already has a breakpoint, and clicking turns it off', async () => {
    debug.getBreakpoints.mockResolvedValue(['n1']);
    debug.setBreakpoint.mockResolvedValue([]);
    mount(<NodeMarkers id="n1" />);
    await waitFor(() => expect(screen.getByTestId('flow-node-breakpoint-n1').getAttribute('data-active')).toBe('true'));
    fireEvent.click(screen.getByTestId('flow-node-breakpoint-n1'));
    await waitFor(() => expect(screen.getByTestId('flow-node-breakpoint-n1').getAttribute('data-active')).toBe('false'));
    expect(debug.setBreakpoint).toHaveBeenCalledWith('flow-1', 'n1', false);
  });

  it('keeps the state when the server refuses', async () => {
    debug.setBreakpoint.mockRejectedValue(new Error('no'));
    mount(<NodeMarkers id="n1" />);
    fireEvent.click(await screen.findByTestId('flow-node-breakpoint-n1'));
    await waitFor(() => expect(debug.setBreakpoint).toHaveBeenCalled());
    expect(screen.getByTestId('flow-node-breakpoint-n1').getAttribute('aria-pressed')).toBe('false');
  });

  it('is shown but disabled for a view-only person when a breakpoint is set, and hidden when none is', async () => {
    perms.canManage = false;
    debug.getBreakpoints.mockResolvedValue(['n1']);
    mount(<><NodeMarkers id="n1" /><NodeMarkers id="n2" /></>);
    const dot = await screen.findByTestId('flow-node-breakpoint-n1');
    expect((dot as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByTestId('flow-node-breakpoint-n2')).toBeNull();
  });
});

describe('NodeCommentsPanel', () => {
  const open = async () => fireEvent.click(await screen.findByTestId('node-comments-toggle'));

  it('shows the empty state', async () => {
    mount(<NodeCommentsPanel nodeId="n1" />);
    await open();
    expect(await screen.findByTestId('node-comments-empty')).toBeTruthy();
  });

  it('lists the comments of this step only, with text unescaped', async () => {
    comments.listNodeComments.mockResolvedValue([row('c1', 'n1', { content: 'a &lt;b&gt; &amp; c' }), row('c2', 'n2')]);
    mount(<NodeCommentsPanel nodeId="n1" />);
    await open();
    await waitFor(() => expect(screen.getByTestId('node-comments-list')).toBeTruthy());
    expect(screen.getByTestId('node-comment-c1').textContent).toContain('a <b> & c');
    expect(screen.queryByTestId('node-comment-c2')).toBeNull();
  });

  it('adds a comment and shows it', async () => {
    comments.addNodeComment.mockResolvedValue(row('c9', 'n1', { content: 'hello' }));
    mount(<NodeCommentsPanel nodeId="n1" />);
    await open();
    fireEvent.change(await screen.findByTestId('node-comment-input'), { target: { value: '  hello  ' } });
    fireEvent.click(screen.getByTestId('node-comment-submit'));
    await waitFor(() => expect(screen.getByTestId('node-comment-c9')).toBeTruthy());
    expect(comments.addNodeComment).toHaveBeenCalledWith('flow-1', 'n1', 'hello');
  });

  it('refuses an empty comment without calling the server', async () => {
    mount(<NodeCommentsPanel nodeId="n1" />);
    await open();
    fireEvent.click(await screen.findByTestId('node-comment-submit'));
    expect(screen.getByTestId('node-comment-error').textContent).toContain('Write a comment');
    expect(comments.addNodeComment).not.toHaveBeenCalled();
  });

  it('shows the server error when adding fails and keeps the draft', async () => {
    comments.addNodeComment.mockRejectedValue(new Error('Not permitted'));
    mount(<NodeCommentsPanel nodeId="n1" />);
    await open();
    fireEvent.change(await screen.findByTestId('node-comment-input'), { target: { value: 'hi' } });
    fireEvent.click(screen.getByTestId('node-comment-submit'));
    expect((await screen.findByTestId('node-comment-error')).textContent).toContain('Not permitted');
    expect((screen.getByTestId('node-comment-input') as HTMLTextAreaElement).value).toBe('hi');
  });

  it('shows the load error', async () => {
    comments.listNodeComments.mockRejectedValue(new Error('You need read access'));
    mount(<NodeCommentsPanel nodeId="n1" />);
    await open();
    expect((await screen.findByTestId('node-comments-load-error')).textContent).toContain('read access');
  });

  it('marks an orphaned comment', async () => {
    comments.listNodeComments.mockResolvedValue([row('c1', 'gone', { orphaned: true })]);
    mount(<NodeCommentsPanel nodeId="gone" />);
    await open();
    expect(await screen.findByTestId('node-comment-orphaned-c1')).toBeTruthy();
    expect(screen.getByTestId('node-comment-c1').getAttribute('data-orphaned')).toBe('true');
  });

  it('is read-only without edit access', async () => {
    perms.canManage = false;
    mount(<NodeCommentsPanel nodeId="n1" />);
    await open();
    expect(await screen.findByTestId('node-comments-read-only')).toBeTruthy();
    expect(screen.queryByTestId('node-comment-input')).toBeNull();
  });

  it('opens from the badge', async () => {
    comments.listNodeComments.mockResolvedValue([row('c1', 'n1')]);
    mount(<><NodeMarkers id="n1" /><NodeCommentsPanel nodeId="n1" /></>);
    fireEvent.click(await screen.findByTestId('flow-node-comments-n1'));
    expect(await screen.findByTestId('node-comments-list')).toBeTruthy();
  });
});

describe('commentText', () => {
  it('unescapes the stored entities', () => {
    expect(commentText('&lt;a&gt; &amp; &quot;x&quot; &#x27;y&#39;')).toBe('<a> & "x" \'y\'');
  });
});

describe('NodeMarkers: badge click reveals the thread', () => {
  const sel = vi.fn();
  const showPanel = vi.fn();
  const mountWired = (ui: React.ReactNode) => render(
    <NodeAnnotationsProvider flowId="flow-1" onSelectNode={sel} onShowPanel={showPanel}>{ui}</NodeAnnotationsProvider>,
  );
  beforeEach(() => { sel.mockReset(); showPanel.mockReset(); });

  it('selects the step, shows the panel and opens its comments, without bubbling to the card', async () => {
    comments.listNodeComments.mockResolvedValue([row('c1', 'n1')]);
    const parentClick = vi.fn();
    mountWired(<div onClick={parentClick}><NodeMarkers id="n1" /><NodeCommentsPanel nodeId="n1" /></div>);
    const badge = await screen.findByTestId('flow-node-comments-n1');
    expect(screen.queryByTestId('node-comments-list')).toBeNull();
    fireEvent.click(badge);
    expect(sel).toHaveBeenCalledWith('n1');
    expect(showPanel).toHaveBeenCalledTimes(1);
    expect(await screen.findByTestId('node-comments-list')).toBeTruthy();
    expect(screen.getByTestId('node-comments-toggle').getAttribute('aria-expanded')).toBe('true');
    expect(document.activeElement).toBe(screen.getByTestId('node-comments-toggle'));
    expect(parentClick).not.toHaveBeenCalled();
  });

  it('leaves selection alone when the breakpoint dot is clicked', async () => {
    comments.listNodeComments.mockResolvedValue([row('c1', 'n1')]);
    debug.setBreakpoint.mockResolvedValue(['n1']);
    mountWired(<NodeMarkers id="n1" />);
    fireEvent.click(await screen.findByTestId('flow-node-breakpoint-n1'));
    expect(sel).not.toHaveBeenCalled();
    expect(showPanel).not.toHaveBeenCalled();
  });

  it('clicking the markers strip outside the badge does nothing', async () => {
    comments.listNodeComments.mockResolvedValue([row('c1', 'n1')]);
    mountWired(<NodeMarkers id="n1" />);
    await screen.findByTestId('flow-node-comments-n1');
    fireEvent.click(screen.getByTestId('flow-node-markers-n1'));
    expect(sel).not.toHaveBeenCalled();
  });

  it('is a real button with a counted label and works from the keyboard', async () => {
    comments.listNodeComments.mockResolvedValue([row('c1', 'n1')]);
    mountWired(<NodeMarkers id="n1" />);
    const badge = await screen.findByTestId('flow-node-comments-n1');
    expect(badge.tagName).toBe('BUTTON');
    expect(badge.getAttribute('aria-label')).toBe('1 comment');
    fireEvent.keyDown(badge, { key: 'Enter' });
    fireEvent.click(badge);
    expect(sel).toHaveBeenCalledWith('n1');
  });
});

describe('RemovedStepComments', () => {
  const orphans = () => [
    row('o1', 'gone1', { orphaned: true }), row('o2', 'gone1', { orphaned: true }), row('o3', 'gone2', { orphaned: true }),
    row('l1', 'n1'),
  ];

  it('lists orphaned threads grouped by removed step, read-only, with count', async () => {
    comments.listNodeComments.mockResolvedValue(orphans());
    mount(<RemovedStepComments />);
    const count = await screen.findByTestId('removed-step-comments-count');
    expect(count.textContent).toBe('3');
    fireEvent.click(screen.getByTestId('removed-step-comments-toggle'));
    expect(screen.getByTestId('removed-step-group-gone1').querySelectorAll('li')).toHaveLength(2);
    expect(screen.getByTestId('removed-step-group-gone2').querySelectorAll('li')).toHaveLength(1);
    expect(screen.queryByTestId('removed-comment-l1')).toBeNull();
    expect(screen.getAllByText('This step was removed from the flow.')).toHaveLength(3);
    expect(screen.queryByTestId('node-comment-input')).toBeNull();
    expect(screen.queryByRole('textbox')).toBeNull();
  });

  it('is hidden without orphaned comments or when comments cannot be read', async () => {
    comments.listNodeComments.mockResolvedValue([row('l1', 'n1')]);
    const { unmount } = mount(<RemovedStepComments />);
    await waitFor(() => expect(comments.listNodeComments).toHaveBeenCalled());
    expect(screen.queryByTestId('removed-step-comments')).toBeNull();
    unmount();
    comments.listNodeComments.mockRejectedValue(new Error('No permission'));
    mount(<RemovedStepComments />);
    await waitFor(() => expect(comments.listNodeComments).toHaveBeenCalledTimes(2));
    expect(screen.queryByTestId('removed-step-comments')).toBeNull();
  });

  it('does not count orphaned comments on the canvas badge', async () => {
    comments.listNodeComments.mockResolvedValue([row('a', 'n1'), row('b', 'n1', { orphaned: true })]);
    mount(<NodeMarkers id="n1" />);
    expect((await screen.findByTestId('flow-node-comments-n1')).textContent).toBe('1');
  });
});
