import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import type { SetupCatalogEntry } from '@/services/decision/decisionApi';
import type { AIProvider } from '@/types/agent.types';

export const catalogKey = (e: SetupCatalogEntry) => `${e.provider_brand}::${e.model_name}`;

interface AddDeploymentDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  adding: boolean;
  catalog: SetupCatalogEntry[];
  providers: AIProvider[];
  onAdd: (entry: SetupCatalogEntry, provider: string) => void;
  /** Called when the person wants to set up or manage a provider; gets the chosen model and provider. */
  onManageProviders: (entry: SetupCatalogEntry | null, provider: string) => void;
}

/** Connect a catalog decision model through one of the site's providers. */
export function AddDeploymentDialog({
  open,
  onOpenChange,
  adding,
  catalog,
  providers,
  onAdd,
  onManageProviders,
}: AddDeploymentDialogProps) {
  const navigate = useNavigate();
  const [addEntryKey, setAddEntryKey] = useState('');
  const [addProvider, setAddProvider] = useState('');

  useEffect(() => {
    if (open) {
      setAddEntryKey('');
      setAddProvider('');
    }
  }, [open]);

  const addEntry = catalog.find((e) => catalogKey(e) === addEntryKey) || null;
  const brandProviders = addEntry ? providers.filter((p) => p.provider_brand === addEntry.provider_brand) : [];
  const handleManageProviders = () => onManageProviders(addEntry, addProvider);

  return (
      <Dialog open={open} onOpenChange={(next) => !adding && onOpenChange(next)}>
        <DialogContent className="sm:max-w-[520px] max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Add deployment</DialogTitle>
            <DialogDescription>
              Connect a catalog decision model through one of your providers. A connection test runs
              on create; the deployment is enabled only if it passes.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-4">
            <div className="space-y-2">
              <Label htmlFor="add_entry">
                Model <span className="text-destructive">*</span>
              </Label>
              <Select
                value={addEntryKey}
                onValueChange={(v) => {
                  setAddEntryKey(v);
                  const entry = catalog.find((e) => catalogKey(e) === v);
                  const match = entry ? providers.filter((p) => p.provider_brand === entry.provider_brand) : [];
                  setAddProvider(match.length === 1 ? match[0].name : '');
                }}
              >
                <SelectTrigger id="add_entry">
                  <SelectValue placeholder={catalog.length ? 'Select a model' : 'Loading catalog...'} />
                </SelectTrigger>
                <SelectContent>
                  {catalog.map((e) => (
                    <SelectItem key={catalogKey(e)} value={catalogKey(e)}>
                      {e.model_name} · {e.provider_brand}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {addEntry && (
                <p className="text-xs text-steel-soft">
                  {addEntry.canonical_model} ({addEntry.model_family}, {addEntry.model_class}) ·{' '}
                  {addEntry.wire_protocol} · {addEntry.endpoint_path}
                </p>
              )}
            </div>

            {addEntry && (
              <div className="space-y-2">
                <Label htmlFor="add_provider">
                  Provider <span className="text-destructive">*</span>
                </Label>
                {brandProviders.length > 0 ? (
                  <Select value={addProvider} onValueChange={setAddProvider}>
                    <SelectTrigger id="add_provider">
                      <SelectValue placeholder="Select a provider" />
                    </SelectTrigger>
                    <SelectContent>
                      {brandProviders.map((p) => (
                        <SelectItem key={p.name} value={p.name}>
                          {p.provider_name}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                ) : (
                  <p className="text-sm text-steel">
                    No {addEntry.provider_brand} provider is set up yet.
                  </p>
                )}
                <p className="text-xs text-steel-soft">
                  {addEntry.provider_ready
                    ? 'Providers and API keys are managed on the Providers page.'
                    : `A ${addEntry.provider_brand} provider needs an API key before this can connect.`}{' '}
                  <button type="button" className="underline hover:text-ink" onClick={handleManageProviders}>
                    {brandProviders.length > 0 ? 'Manage provider' : 'Set up provider'}
                  </button>
                </p>
              </div>
            )}
          </div>

          <p className="text-xs text-steel-soft">
            Model not listed?{' '}
            <button type="button" className="underline hover:text-ink" onClick={() => navigate('/decision-models/setup')}>
              Add any model with the setup wizard
            </button>
          </p>

          <DialogFooter>
            <Button variant="outline" onClick={() => onOpenChange(false)} disabled={adding}>
              Cancel
            </Button>
            <Button onClick={() => addEntry && onAdd(addEntry, addProvider)} disabled={adding || !addEntry || !addProvider}>
              {adding ? (
                <>
                  <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                  Adding...
                </>
              ) : (
                'Add & test'
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
  );
}
