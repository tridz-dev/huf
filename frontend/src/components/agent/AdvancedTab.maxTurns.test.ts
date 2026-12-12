import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

// The Max turns input must not carry a native `max`: AgentFormPage's <form> validates natively,
// so an agent saved above the site ceiling could not be saved (the browser blocks the submit,
// silently when the Advanced tab is hidden). The server clamps; the hint warns.
describe('AdvancedTab max turns input', () => {
  const src = readFileSync(join(__dirname, 'AdvancedTab.tsx'), 'utf8');
  const start = src.indexOf('name="max_turns"');
  const block = src.slice(start, src.indexOf('</FormField>', start));

  it('has no native max attribute that would block saving', () => {
    expect(start).toBeGreaterThan(-1);
    expect(block).not.toMatch(/\smax=/);
  });

  it('still shows the ceiling hint', () => {
    expect(block).toContain('maxTurnsHint(');
  });
});
