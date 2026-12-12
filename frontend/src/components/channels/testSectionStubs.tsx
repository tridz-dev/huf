/**
 * Light stand-ins for the lazily loaded channel sections, so routing tests never import the real
 * (heavy, network-calling) pages. Use inside `vi.mock(path, () => stubSection('Name'))`.
 */
export function stubSection(name: string) {
  return { default: () => <div data-testid={`stub-${name}`}>{name}</div> };
}
