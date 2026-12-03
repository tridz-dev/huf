import { describe, expect, it } from 'vitest';

// One <main> landmark per page inside the app shell: the two shells own it; the components they wrap use a div.
const sources = import.meta.glob(['/src/**/*.tsx', '!/src/**/*.test.tsx'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const code = (p: string) => sources[p].replace(/\/\/.*$/gm, '').replace(/\/\*[\s\S]*?\*\//g, '');
const OWNERS = ['/src/layouts/AppShellFrame.tsx', '/src/layouts/UnifiedLayout.tsx'];
const INSIDE_SHELL = ['/src/components/ui/sidebar.tsx', '/src/layouts/WorkSurfaceFrame.tsx', '/src/pages/HubSimplePage.tsx'];

describe('single main landmark', () => {
  it('each shell renders exactly one main', () => {
    for (const p of OWNERS) expect(code(p).match(/<main[\s>]/g)).toHaveLength(1);
  });
  it('components rendered inside a shell do not add another', () => {
    for (const p of INSIDE_SHELL) expect(code(p)).not.toMatch(/<main[\s>]/);
  });
});
