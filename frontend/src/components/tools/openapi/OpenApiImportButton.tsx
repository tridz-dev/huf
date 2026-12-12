import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { OpenApiImportDialog } from './OpenApiImportDialog';

/** Header button that opens the OpenAPI import dialog; refreshes the caller's tool list after an import. */
export function OpenApiImportButton({ onImported }: { onImported: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="outline" size="sm" className="shrink-0" onClick={() => setOpen(true)}>
        Import OpenAPI
      </Button>
      <OpenApiImportDialog open={open} onOpenChange={setOpen} onImported={onImported} />
    </>
  );
}
