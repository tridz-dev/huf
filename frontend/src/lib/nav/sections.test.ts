import { describe, expect, it } from 'vitest';
import { NAV_SECTIONS, sectionForListPath, sectionMatchesPath, visibleTabs } from './sections';

const section = (id: string) => NAV_SECTIONS.find((s) => s.id === id)!;

describe('nav sections', () => {
  it('lists the tab urls per section', () => {
    expect(NAV_SECTIONS.map((s) => [s.id, s.tabs.map((t) => t.url)])).toEqual([
      ['agents', ['/agents', '/skills', '/prompts']],
      ['flows', ['/flows', '/procedures']],
    ]);
  });

  it('matches tab routes and their sub-paths for sidebar highlighting', () => {
    expect(sectionMatchesPath(section('agents'), '/agents/abc')).toBe(true);
    expect(sectionMatchesPath(section('agents'), '/skills')).toBe(true);
    expect(sectionMatchesPath(section('agents'), '/console')).toBe(true);
    expect(sectionMatchesPath(section('agents'), '/memory')).toBe(false);
    expect(sectionMatchesPath(section('flows'), '/flows/f1')).toBe(true);
    expect(sectionMatchesPath(section('flows'), '/procedures')).toBe(true);
    expect(sectionMatchesPath(section('flows'), '/decisions')).toBe(false);
  });

  it('shows tabs only on list pages, not detail routes', () => {
    expect(sectionForListPath('/procedures/')?.id).toBe('flows');
    expect(sectionForListPath('/skills')?.id).toBe('agents');
    expect(sectionForListPath('/knowledge')).toBeUndefined();
    expect(sectionForListPath('/memory')).toBeUndefined();
    expect(sectionForListPath('/agents/abc')).toBeUndefined();
    expect(sectionForListPath('/flows/f1')).toBeUndefined();
    expect(sectionForListPath('/chat')).toBeUndefined();
  });

  it('hides tabs the user lacks capability for', () => {
    const caps = new Set(['flows.use']);
    const tabs = visibleTabs(section('flows'), (c) => caps.has(c), false).map((t) => t.url);
    expect(tabs).toEqual(['/flows', '/procedures']);
    expect(visibleTabs(section('flows'), () => true, true)).toEqual([]);
  });
});
