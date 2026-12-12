import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Badge } from '@/components/ui/badge';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { linkRoutes } from '@/lib/link-routes';
import { confirmGlobalChangeText, GLOBAL_CHOICES } from '@/lib/cost/priceSourceCopy';
import {
  getGlobalPriceSettings,
  setGlobalPriceSource,
  type GlobalPriceSettings,
} from '@/services/billing/priceSourceApi';
import type { GlobalPriceSource } from '@/types/agent.types';

/** Global default price source, the providers that override it, and how many models each level covers. */
export function PriceSettingsCard() {
  const [settings, setSettings] = useState<GlobalPriceSettings | null>(null);
  const [pending, setPending] = useState<GlobalPriceSource | null>(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(() => {
    getGlobalPriceSettings()
      .then((result) => setSettings(result ?? null))
      .catch(() => setSettings(null));
  }, []);

  useEffect(load, [load]);

  if (!settings) return null;

  const confirm = async () => {
    if (!pending) return;
    setSaving(true);
    try {
      setSettings(await setGlobalPriceSource(pending));
      toast.success(`Default price source is now ${pending}`);
      setPending(null);
    } catch (e) {
      toast.error(getFrappeErrorMessage(e) || "Couldn't change the default price source");
    } finally {
      setSaving(false);
    }
  };

  const { counts } = settings;
  return (
    <div className="space-y-3 rounded-md border border-line p-3" data-testid="price-settings-card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <Label htmlFor="global_price_source">Price settings</Label>
          <p className="text-meta text-steel">
            Where run prices come from when neither the provider nor the model sets a price source.
          </p>
        </div>
        <Select value={settings.default} onValueChange={(v) => v !== settings.default && setPending(v as GlobalPriceSource)}>
          <SelectTrigger id="global_price_source" className="w-44" aria-label="Default price source">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {GLOBAL_CHOICES.map((choice) => (
              <SelectItem key={choice} value={choice}>
                {choice}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <p className="text-meta text-steel-soft" data-testid="price-settings-counts">
        {counts.global} inherit the global default · {counts.provider} follow a provider override · {counts.model} set
        their own · {counts.custom} use custom rates
      </p>
      {settings.providers.length > 0 && (
        <ul className="flex flex-wrap gap-2" aria-label="Providers overriding the default">
          {settings.providers.map((p) => (
            <li key={p.name} className="flex items-center gap-1.5 text-meta">
              <Link to={linkRoutes.aiProvider(p.name)} className="text-signal-ink hover:underline">
                {p.name}
              </Link>
              <Badge variant="pill-warning">{p.setting}</Badge>
            </li>
          ))}
        </ul>
      )}
      <AlertDialog open={pending !== null} onOpenChange={(open) => !open && !saving && setPending(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Change the default to {pending}?</AlertDialogTitle>
            <AlertDialogDescription>{confirmGlobalChangeText(counts.global)}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={saving}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              disabled={saving}
              onClick={(e) => {
                e.preventDefault();
                void confirm();
              }}
            >
              Change default
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
