import { describe, expect, it } from 'vitest';
import { NAV_SECTIONS, sectionForListPath, sectionMatchesPath, visibleTabs } from './sections';

const section = (id: string) => NAV_SECTIONS.find((s) => s.id === id)!;

describe('nav sections', () => {
  it('lists the tab urls per section', () => {
    expect(NAV_SECTIONS.map((s) => [s.id, s.tabs.map((t) => t.url)])).toEqual([
      ['agents', ['/agents', '/skills', '/prompts', '/memory', '/playground']],
      ['workflows', ['/flows', '/procedures', '/automations', '/decisions']],
      ['data', ['/knowledge', '/data']],
      ['activity', ['/executions', '/dashboard']],
    ]);
  });

  it('matches tab routes and their sub-paths for sidebar highlighting', () => {
    expect(sectionMatchesPath(section('agents'), '/agents/abc')).toBe(true);
    expect(sectionMatchesPath(section('agents'), '/skills')).toBe(true);
    expect(sectionMatchesPath(section('workflows'), '/flows/f1')).toBe(true);
    expect(sectionMatchesPath(section('workflows'), '/decision-policies/x')).toBe(true);
    expect(sectionMatchesPath(section('data'), '/database')).toBe(false);
    expect(sectionMatchesPath(section('activity'), '/agents')).toBe(false);
  });

  it('shows tabs only on list pages, not detail routes', () => {
    expect(sectionForListPath('/knowledge')?.id).toBe('data');
    expect(sectionForListPath('/procedures/')?.id).toBe('workflows');
    expect(sectionForListPath('/agents/abc')).toBeUndefined();
    expect(sectionForListPath('/flows/f1')).toBeUndefined();
    expect(sectionForListPath('/chat')).toBeUndefined();
  });

  it('hides tabs the user lacks capability for', () => {
    const caps = new Set(['flows.use']);
    const tabs = visibleTabs(section('workflows'), (c) => caps.has(c), false).map((t) => t.url);
    expect(tabs).toEqual(['/flows', '/procedures']);
    expect(visibleTabs(section('workflows'), () => true, true)).toEqual([]);
  });
});
