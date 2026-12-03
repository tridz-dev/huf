// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { attachMessage } from './attachFeedback';

describe('attachMessage', () => {
  it('reports a stored link', () => {
    const m = attachMessage('Docs', 'added to this agent', { saved: ['knowledge'] });
    expect(m.kind).toBe('success');
    expect(m.description).toMatch(/Saved to the agent/);
  });
  it('is honest on partial failure: link stored, another section not', () => {
    const m = attachMessage('Docs', 'added to this agent', { saved: ['knowledge'], failed: { section: 'advanced', message: 'Bad value' } });
    expect(m.title).toMatch(/and saved/);
    expect(m.description).toMatch(/Advanced changes did not save: Bad value/);
    expect(m.retry).toBeUndefined();
  });
  it('says not saved and offers retry when the knowledge section failed', () => {
    const m = attachMessage('Docs', 'added to this agent', { saved: [], failed: { section: 'knowledge', message: 'Timed out' } });
    expect(m.kind).toBe('error');
    expect(m.title).toMatch(/not saved/);
    expect(m.retry).toBe(true);
  });
  it('a new agent keeps it local', () => {
    expect(attachMessage('Docs', 'added', { saved: [], local: true }).description).toMatch(/saved with the agent/);
  });
});
