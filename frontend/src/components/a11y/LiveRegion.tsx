import type { ReactNode } from 'react';

interface LiveRegionProps {
  /** The announcement. Changing it is what screen readers read out. */
  children: ReactNode;
  /** `polite` for progress and success, `assertive` only for blocking errors. */
  politeness?: 'polite' | 'assertive';
  /** Keep it in the layout (true) or visually hidden for screen readers only (default). */
  visible?: boolean;
  className?: string;
  'data-testid'?: string;
}

/**
 * Announces status/progress changes (WCAG 4.1.3). The region stays mounted so
 * assistive tech registers it before the text changes; render it once per
 * surface and update its children.
 */
export function LiveRegion({ children, politeness = 'polite', visible = false, className, ...rest }: LiveRegionProps) {
  return (
    <div
      role={politeness === 'assertive' ? 'alert' : 'status'}
      aria-live={politeness}
      aria-atomic="true"
      className={visible ? className : ['sr-only', className].filter(Boolean).join(' ')}
      data-testid={rest['data-testid']}
    >
      {children}
    </div>
  );
}
