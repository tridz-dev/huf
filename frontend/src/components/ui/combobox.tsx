import * as React from 'react';
import { Check, ChevronsUpDown } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover';
import { LinkFieldAction } from '@/components/ui/link-field-control';

export interface ComboboxOption {
  value: string;
  label: string;
  subtitle?: string;
  action?: () => void;
  /** Heading of the group this option belongs to; groups render in insertion order. */
  group?: string;
  /** Rendered right of the group heading; the first option of the group wins. */
  groupMeta?: React.ReactNode;
  /** Right-side hint on the option row. */
  meta?: React.ReactNode;
  /** Leading icon, shown before the label. */
  icon?: React.ReactNode;
  /** What the closed trigger shows when this option is selected (defaults to the label). */
  triggerLabel?: React.ReactNode;
  /** Icon on the closed trigger when selected (defaults to `icon`). */
  triggerIcon?: React.ReactNode;
}

export interface ComboboxProps {
  /**
   * Rendered on the trigger so a sibling `<Label htmlFor>` actually resolves.
   * Without it every `<Label htmlFor="x"><Combobox/></Label>` pairing in the
   * app is a dangling association: clicking the label does nothing and
   * assistive tech cannot pair the two.
   */
  id?: string;
  /** Stable hook for end-to-end tests; rendered as data-testid on the trigger. */
  testId?: string;
  options: ComboboxOption[];
  value?: string;
  onValueChange?: (value: string) => void;
  placeholder?: string;
  disabled?: boolean;
  emptyText?: string;
  searchPlaceholder?: string;
  linkTo?: (value: string) => string | undefined;
  onSearchChange?: (search: string) => void;
  shouldFilter?: boolean;
  className?: string;
  /** Trigger height token: sm/default/lg = 30/34/38px, same as Input. */
  size?: 'default' | 'sm' | 'lg';
  /** Optional controlled open state. Uncontrolled when omitted. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  /** Rendered below the list. */
  footer?: React.ReactNode;
}

export function Combobox({
  id,
  testId,
  options,
  value,

  onValueChange,
  placeholder = 'Select option...',
  disabled = false,
  emptyText = 'No option found.',
  searchPlaceholder = 'Search...',
  linkTo,
  onSearchChange,
  shouldFilter,
  className,
  size = 'default',
  open: openProp,
  onOpenChange,
  footer,
}: ComboboxProps) {
  const [internalOpen, setInternalOpen] = React.useState(false);
  const isControlled = openProp !== undefined;
  const open = isControlled ? openProp : internalOpen;
  const setOpen = (next: boolean) => {
    if (!isControlled) setInternalOpen(next);
    onOpenChange?.(next);
  };

  const selectedOption = options.find((option) => option.value === value);
  const href = value && linkTo ? linkTo(value) : undefined;
  const showLink = Boolean(href) && !disabled;

  const segments: { group?: string; groupMeta?: React.ReactNode; options: ComboboxOption[] }[] = [];
  for (const option of options) {
    let seg = segments.find((x) => x.group === option.group);
    if (!seg) {
      seg = { group: option.group, groupMeta: option.groupMeta, options: [] };
      segments.push(seg);
    }
    seg.options.push(option);
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          id={id}
          data-testid={testId}
          variant="outline"
          size={size}
          role="combobox"
          aria-expanded={open}
          className={cn('w-full justify-between bg-transparent font-normal', className)}
          disabled={disabled}
        >
          {selectedOption ? (
            <span className="flex min-w-0 flex-1 items-center gap-2 text-left">
              {(selectedOption.triggerIcon ?? selectedOption.icon) ? (
                <span className="flex shrink-0 items-center">{selectedOption.triggerIcon ?? selectedOption.icon}</span>
              ) : null}
              <span className="truncate">{selectedOption.triggerLabel ?? selectedOption.label}</span>
            </span>
          ) : (
            <span className="min-w-0 flex-1 truncate text-left text-muted-foreground">{placeholder}</span>
          )}
          <div className="flex shrink-0 items-center gap-0.5">
            {showLink && href ? <LinkFieldAction href={href} /> : null}
            <ChevronsUpDown className="h-4 w-4 shrink-0 opacity-50" />
          </div>
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-[var(--radix-popover-trigger-width)] p-0" align="start">
        <Command shouldFilter={shouldFilter}>
          <CommandInput placeholder={searchPlaceholder} onValueChange={onSearchChange} />
          <CommandList>
            <CommandEmpty>{emptyText}</CommandEmpty>
            {segments.map((seg) => (
              <CommandGroup
                key={seg.group ?? '__ungrouped__'}
                heading={
                  seg.group ? (
                    <div className="flex items-center justify-between gap-2">
                      <span>{seg.group}</span>
                      {seg.groupMeta ? <span className="flex items-center gap-1.5 normal-case">{seg.groupMeta}</span> : null}
                    </div>
                  ) : undefined
                }
              >
                {seg.options.map((option) => (
                  <CommandItem
                    key={option.value}
                    value={option.value}
                    keywords={[option.label, ...(option.subtitle ? [option.subtitle] : [])]}
                    data-testid={testId ? `${testId}-option-${option.value}` : undefined}
                    onSelect={() => {
                     if (option.action) {
                       option.action();
		     setOpen(false);
		     return;
                      }
                      onValueChange?.(option.value === value ? '' : option.value);
                      setOpen(false);
                    }}
                  >
                    <Check
                      className={cn(
                        'mr-2 h-4 w-4',
                        value === option.value ? 'opacity-100' : 'opacity-0'
                      )}
                    />
                    {option.icon ? <span className="mr-2 flex shrink-0 items-center">{option.icon}</span> : null}
                    <div className="flex min-w-0 flex-1 flex-col">
                      <span className="truncate">{option.label}</span>
                      {option.subtitle ? (
                        <span className="truncate text-xs text-muted-foreground">{option.subtitle}</span>
                      ) : null}
                    </div>
                    {option.meta ? <span className="ml-2 shrink-0 text-xs text-muted-foreground">{option.meta}</span> : null}
                  </CommandItem>
                ))}
              </CommandGroup>
            ))}
          </CommandList>
          {footer ? <div className="border-t px-3 py-2 text-sm">{footer}</div> : null}
        </Command>
      </PopoverContent>
    </Popover>
  );
}
