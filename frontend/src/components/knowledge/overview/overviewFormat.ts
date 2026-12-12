/** Number and chart helpers for the Knowledge Overview. Missing data is never shown as 0. */
export const NO_DATA = 'No data';

export function formatPct(v: number | null | undefined): string {
  return v == null ? NO_DATA : `${(v * 100).toFixed(1)}%`;
}

export function formatMoney(v: number): string {
  return `$${v.toFixed(2)}`;
}

/** Sum of the amounts as displayed (each rounded to cents), so a total always equals the rows above it. */
export function sumDisplayedMoney(values: number[]): number {
  return values.reduce((acc, v) => acc + Math.round(v * 100), 0) / 100;
}

export type DeltaKind = 'count' | 'score' | 'rate-bad';
export interface Delta {
  text: string;
  tone: 'good' | 'bad' | 'neutral';
}

/** Change against the prior period, or null when there is nothing to compare. */
export function deltaLabel(current: number | null, prior: number | null, kind: DeltaKind): Delta | null {
  if (current == null || prior == null) return null;
  if (kind === 'count') {
    if (prior === 0) return null;
    const p = Math.round(((current - prior) / prior) * 100);
    return { text: `${p >= 0 ? '+' : ''}${p}% vs prior`, tone: 'neutral' };
  }
  const diff = current - prior;
  if (kind === 'score') {
    return { text: `${diff >= 0 ? '+' : ''}${diff.toFixed(2)}`, tone: diff >= 0 ? 'good' : 'bad' };
  }
  const pts = diff * 100;
  return { text: `${pts >= 0 ? '+' : ''}${pts.toFixed(1)} pts`, tone: pts > 0 ? 'bad' : 'good' };
}

/** SVG polyline points for a 0..1 series; null days are skipped, y grows downward. */
export function sparkPoints(values: Array<number | null>, width: number, height: number): string {
  if (!values.length) return '';
  const step = values.length > 1 ? width / (values.length - 1) : 0;
  return values
    .map((v, i) => (v == null ? null : `${Math.round(i * step * 10) / 10},${Math.round((1 - Math.max(0, Math.min(1, v))) * height * 10) / 10}`))
    .filter(Boolean)
    .join(' ');
}
