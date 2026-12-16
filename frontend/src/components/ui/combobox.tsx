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
          className={cn('w-full justify-between bg-panel hover:border-input-hover font-normal', className)}
          disabled={disabled}
        >
          {selectedOption ? (
            <span className="min-w-0 flex-1 truncate text-left">{selectedOption.label}</span>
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
            <CommandGroup>
              {options.map((option) => (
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
                  <div className="flex min-w-0 flex-col">
                    <span className="truncate">{option.label}</span>
                    {option.subtitle ? (
                      <span className="truncate text-xs text-muted-foreground">{option.subtitle}</span>
                    ) : null}
                  </div>
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
