import * as React from 'react';
import * as DialogPrimitive from '@radix-ui/react-dialog';
import { Cross2Icon } from '@radix-ui/react-icons';
import { useRestoreFocus } from '@/lib/ui/useRestoreFocus';
import { dismissPassiveToasts } from '@/lib/ui/dismissPassiveToasts';

import { cn } from '@/lib/utils';

/*
 * final2-04: a "saved" toast left over from the last action sat on the new dialog's bottom edge. Passive toasts are cleared when
 * the dialog OPENS (the open flag turns true), not when its content mounts: a dialog that swaps views or re-mounts its content
 * (e.g. an import dialog moving to its result) must not dismiss the toast that very result just raised.
 */
const Dialog = ({ open, defaultOpen, ...props }: React.ComponentProps<typeof DialogPrimitive.Root>) => {
  const isOpen = open ?? undefined;
  useRestoreFocus(open);
  const wasOpen = React.useRef(false);
  React.useEffect(() => {
    if (isOpen && !wasOpen.current) dismissPassiveToasts();
    if (isOpen !== undefined) wasOpen.current = !!isOpen;
  }, [isOpen]);
  React.useEffect(() => {
    if (open === undefined && defaultOpen) dismissPassiveToasts();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return <DialogPrimitive.Root open={open} defaultOpen={defaultOpen} {...props} />;
};
Dialog.displayName = 'Dialog';

const DialogTrigger = DialogPrimitive.Trigger;

const DialogPortal = DialogPrimitive.Portal;

const DialogClose = DialogPrimitive.Close;

/*
 * repair-c-01: no exit animation on purpose. While a closing dialog fades out, Radix keeps it mounted: its overlay still catches
 * clicks and <body> keeps pointer-events:none, so a click right after "Save" (while the "saved" toast already shows) was swallowed.
 * Without a closing animation the dialog unmounts and releases the page in the same frame.
 */
const DialogOverlay = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Overlay>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Overlay>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Overlay
    ref={ref}
    className={cn(
      'fixed inset-0 z-50 bg-black/[.28] backdrop-blur-[2px] data-[state=open]:animate-in data-[state=open]:motion-reduce:!animate-none data-[state=open]:fade-in-0',
      className
    )}
    {...props}
  />
));
DialogOverlay.displayName = DialogPrimitive.Overlay.displayName;

const DialogContent = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Content>
>(({ className, children, ...props }, ref) => {
  return (
  <DialogPortal>
    <DialogOverlay />
    <DialogPrimitive.Content
      ref={ref}
      data-slot="dialog-content"
      className={cn(
        'fixed inset-0 z-50 grid w-full max-w-[100vw] gap-4 border-0 bg-panel p-6 shadow-[0_24px_60px_-20px_rgba(0,0,0,.28)] duration-200 data-[state=open]:animate-in data-[state=open]:motion-reduce:!animate-none data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95 data-[state=open]:slide-in-from-left-1/2 data-[state=open]:slide-in-from-top-[48%] rounded-[16px] max-h-[100dvh] overflow-y-auto sm:inset-auto sm:left-[50%] sm:top-[50%] sm:translate-x-[-50%] sm:translate-y-[-50%] sm:max-w-[720px] sm:max-h-[calc(100vh-48px)] sm:h-auto sm:rounded-[16px] sm:border',
        className
      )}
      {...props}
    >
      {children}
      <DialogPrimitive.Close className="absolute right-4 top-4 rounded-sm opacity-70 ring-offset-background transition-opacity hover:opacity-100 focus:outline-none focus:ring-2 focus:ring-ring focus:ring-offset-2 disabled:pointer-events-none data-[state=open]:bg-accent data-[state=open]:text-muted-foreground">
        <Cross2Icon className="h-4 w-4" />
        <span className="sr-only">Close</span>
      </DialogPrimitive.Close>
    </DialogPrimitive.Content>
  </DialogPortal>
  );
});
DialogContent.displayName = DialogPrimitive.Content.displayName;

const DialogHeader = ({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) => (
  <div
    className={cn(
      'flex flex-col space-y-1.5 text-center sm:text-left',
      className
    )}
    {...props}
  />
);
DialogHeader.displayName = 'DialogHeader';

const DialogFooter = ({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) => (
  <div
    className={cn(
      'flex flex-col-reverse sm:flex-row sm:justify-end sm:space-x-2',
      className
    )}
    {...props}
  />
);
DialogFooter.displayName = 'DialogFooter';

const DialogTitle = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Title>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Title>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Title
    ref={ref}
    className={cn(
      'text-lg font-semibold leading-none tracking-tight',
      className
    )}
    {...props}
  />
));
DialogTitle.displayName = DialogPrimitive.Title.displayName;

const DialogDescription = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Description>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Description>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Description
    ref={ref}
    className={cn('text-sm text-muted-foreground', className)}
    {...props}
  />
));
DialogDescription.displayName = DialogPrimitive.Description.displayName;

export {
  Dialog,
  DialogPortal,
  DialogOverlay,
  DialogTrigger,
  DialogClose,
  DialogContent,
  DialogHeader,
  DialogFooter,
  DialogTitle,
  DialogDescription,
};
