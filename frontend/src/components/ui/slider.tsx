import * as React from 'react';
import * as SliderPrimitive from '@radix-ui/react-slider';

import { cn } from '@/lib/utils';

/** A slider must be named: tsc rejects one with neither aria-label nor aria-labelledby. */
export type SliderName =
  | { 'aria-label': string; 'aria-labelledby'?: string }
  | { 'aria-labelledby': string; 'aria-label'?: string };

const Slider = React.forwardRef<
  React.ElementRef<typeof SliderPrimitive.Root>,
  Omit<React.ComponentPropsWithoutRef<typeof SliderPrimitive.Root>, 'aria-label' | 'aria-labelledby'> &
    SliderName & {
      /** Spoken value, e.g. "Off" for 0. Defaults to the number. */
      valueText?: (value: number) => string;
    }
>(({ className, 'aria-label': ariaLabel, 'aria-labelledby': ariaLabelledBy, valueText, ...props }, ref) => {
  // Radix puts role=slider on each Thumb, not the Root, so the name and value text belong on the Thumbs.
  const values = props.value ?? props.defaultValue ?? [props.min ?? 0];
  return (
  <SliderPrimitive.Root
    ref={ref}
    className={cn(
      'relative flex w-full touch-none select-none items-center px-1',
      className
    )}
    {...props}
  >
    <SliderPrimitive.Track className="relative h-2 w-full grow overflow-hidden rounded-full bg-line">
      <SliderPrimitive.Range className="absolute h-full bg-ink" />
    </SliderPrimitive.Track>
    {values.map((v, i) => (
    <SliderPrimitive.Thumb
      key={i}
      aria-label={ariaLabel}
      aria-labelledby={ariaLabelledBy}
      aria-valuetext={valueText ? valueText(v) : undefined}
      className="block h-4 w-4 rounded-full border-2 border-ink bg-panel transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-signal disabled:pointer-events-none disabled:opacity-50"
    />
    ))}
  </SliderPrimitive.Root>
  );
});
Slider.displayName = SliderPrimitive.Root.displayName;

export { Slider };
