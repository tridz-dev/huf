import axe from 'axe-core';

type Violation = { id: string; impact?: string | null; nodes: { target: unknown[] }[] };

/**
 * Run axe-core (WCAG 2.0/2.1 A and AA) against a rendered node. Colour contrast
 * and landmark rules need real layout and a full page, so they are left to the
 * browser pass; everything structural (names, roles, ARIA references) runs here.
 */
export async function axeViolations(container: Element = document.body): Promise<string[]> {
  const result = await axe.run(container, {
    runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] },
    rules: { 'color-contrast': { enabled: false }, region: { enabled: false } },
  });
  return (result.violations as Violation[]).map(
    (v) => `${v.id} (${v.impact}) x${v.nodes.length}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`,
  );
}
