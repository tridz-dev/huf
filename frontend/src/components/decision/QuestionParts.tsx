import type { ReactNode } from 'react';
import { Label } from '@/components/ui/label';
import { cn } from '@/lib/utils';

/** Compact field label: small text with the explanation as a native tooltip. */
export function FieldLabel({
  children,
  hint,
  className,
  htmlFor,
}: {
  children: ReactNode;
  hint?: string;
  className?: string;
  htmlFor?: string;
}) {
  return (
    <Label
      htmlFor={htmlFor}
      className={cn(
        'mb-1 block text-xs font-medium text-steel',
        hint && 'cursor-help underline decoration-dotted decoration-line underline-offset-2',
        className,
      )}
      title={hint}
    >
      {children}
    </Label>
  );
}

export function SectionHeader({ title, hint, action }: { title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-2">
      {/* Plain concatenation, not cn(): tailwind-merge drops the custom text-eyebrow size. */}
      <span
        className={`font-mono text-eyebrow font-medium uppercase text-steel${hint ? ' cursor-help underline decoration-dotted decoration-line underline-offset-2' : ''}`}
        title={hint}
      >
        {title}
      </span>
      {action}
    </div>
  );
}

export const compactTextarea = 'min-h-0 resize-y px-2.5 py-1.5 text-xs';
