import type { OpenApiKind, OpenApiOperation } from '@/services/openapi/openApiImportApi';

export const UNTAGGED = 'untagged';

export function effectiveKind(op: OpenApiOperation, overrides: Record<string, OpenApiKind>): OpenApiKind {
  return overrides[op.operation_id] ?? op.classification;
}

/** Destructive and unsupported operations start unselected; everything else is selected. */
export function defaultSelection(
  ops: OpenApiOperation[],
  overrides: Record<string, OpenApiKind> = {},
): Set<string> {
  return new Set(
    ops
      .filter((op) => op.unsupported.length === 0 && effectiveKind(op, overrides) !== 'destructive')
      .map((op) => op.operation_id),
  );
}

export function filterOperations(ops: OpenApiOperation[], query: string): OpenApiOperation[] {
  const q = query.trim().toLowerCase();
  if (!q) return ops;
  return ops.filter((op) =>
    [op.operation_id, op.path, op.method, op.summary ?? '', ...(op.tags ?? [])].some((s) =>
      s.toLowerCase().includes(q),
    ),
  );
}

export function groupByTag(ops: OpenApiOperation[]): [string, OpenApiOperation[]][] {
  const groups = new Map<string, OpenApiOperation[]>();
  for (const op of ops) {
    const tag = op.tags?.[0] || UNTAGGED;
    groups.set(tag, [...(groups.get(tag) ?? []), op]);
  }
  return [...groups.entries()].sort(([a], [b]) => (a === UNTAGGED ? 1 : b === UNTAGGED ? -1 : a.localeCompare(b)));
}

/** Only operations the server can actually import may be toggled on. */
export function toggleSelection(
  selected: Set<string>,
  op: OpenApiOperation,
  checked: boolean,
): Set<string> {
  const next = new Set(selected);
  if (checked && op.unsupported.length === 0) next.add(op.operation_id);
  else next.delete(op.operation_id);
  return next;
}

/** Overrides that differ from the server classification; "read" overrides are explicit sign-off. */
export function setOverride(
  overrides: Record<string, OpenApiKind>,
  op: OpenApiOperation,
  kind: OpenApiKind,
): Record<string, OpenApiKind> {
  const next = { ...overrides };
  if (kind === op.classification) delete next[op.operation_id];
  else next[op.operation_id] = kind;
  return next;
}

/** Overrides restricted to selected operations (what the commit call should send). */
export function overridesFor(
  overrides: Record<string, OpenApiKind>,
  selected: Set<string>,
): Record<string, OpenApiKind> {
  return Object.fromEntries(Object.entries(overrides).filter(([id]) => selected.has(id)));
}
