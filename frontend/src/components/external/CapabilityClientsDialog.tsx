import { useEffect, useState } from 'react';
import { Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Field } from '@/components/ui/field';
import { Badge } from '@/components/ui/badge';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import {
  listClientOptions,
  saveCapabilityClients,
  type CapabilityClient,
  type ClientOption,
  type ClientType,
  type PublishedCapability,
} from '@/services/external/capabilityApi';

const SELECTABLE: ClientType[] = ['Huf API Key', 'OAuth Client'];

interface Props {
  capability: PublishedCapability | null;
  onOpenChange: (open: boolean) => void;
  onSaved: () => void;
}

/** Add and remove the credentials that may call one capability. No rows means nobody can call it. */
export function CapabilityClientsDialog({ capability, onOpenChange, onSaved }: Props) {
  const [clients, setClients] = useState<CapabilityClient[]>([]);
  const [options, setOptions] = useState<ClientOption[]>([]);
  const [type, setType] = useState<ClientType>('Huf API Key');
  const [ref, setRef] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!capability) return;
    setClients(capability.clients ?? []);
    setRef('');
    setError(null);
    listClientOptions().then(setOptions).catch(() => setOptions([]));
  }, [capability]);

  const suggestions = options.filter((o) => o.type === type);

  const unknownKey = type === 'Huf API Key' && suggestions.length > 0 && ref.trim() !== '' && !suggestions.some((o) => o.value === ref.trim());

  const add = () => {
    const value = ref.trim();
    if (!value) return setError('Choose or type the name of the key or client.');
    if (clients.some((c) => c.client_type === type && c.client_ref === value)) {
      return setError('That client is already authorized.');
    }
    setError(null);
    setClients([...clients, { client_type: type, client_ref: value }]);
    setRef('');
  };

  const save = async () => {
    if (!capability) return;
    setSaving(true);
    try {
      await saveCapabilityClients(capability.name, clients);
      toast.success('Authorized clients updated');
      onSaved();
      onOpenChange(false);
    } catch (e) {
      setError(getFrappeErrorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={!!capability} onOpenChange={(next) => !saving && onOpenChange(next)}>
      <DialogContent className="sm:max-w-[560px]">
        <DialogHeader>
          <DialogTitle>Authorized clients</DialogTitle>
          <DialogDescription>
            Only these credentials can discover and call <strong>{capability?.title}</strong>. With none listed, nobody can.
          </DialogDescription>
        </DialogHeader>
        <ul className="divide-y rounded-md border" aria-label="Authorized clients">
          {clients.length === 0 && <li className="p-3 text-sm text-steel">No clients authorized yet.</li>}
          {clients.map((c) => (
            <li key={`${c.client_type}:${c.client_ref}`} className="flex items-center justify-between gap-2 p-3">
              <span className="min-w-0 truncate text-sm">{c.client_ref}</span>
              <span className="flex items-center gap-2">
                <Badge variant="outline">{c.client_type}</Badge>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={`Remove ${c.client_ref}`}
                  onClick={() => setClients(clients.filter((x) => x !== c))}
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              </span>
            </li>
          ))}
        </ul>
        <div className="grid gap-3 sm:grid-cols-[170px_1fr_auto] sm:items-end">
          <Field label="Kind">
            <Select value={type} onValueChange={(v) => { setType(v as ClientType); setRef(''); }}>
              <SelectTrigger aria-label="Client kind"><SelectValue /></SelectTrigger>
              <SelectContent>
                {SELECTABLE.map((t) => <SelectItem key={t} value={t}>{t}</SelectItem>)}
              </SelectContent>
            </Select>
          </Field>
          <Field label={type === 'Huf API Key' ? 'API key name' : 'OAuth client name'} hint={suggestions.length ? undefined : 'Type the exact name.'}>
            <Input list="capability-client-options" value={ref} onChange={(e) => setRef(e.target.value)} />
          </Field>
          <Button variant="outline" onClick={add}>Add client</Button>
        </div>
        <datalist id="capability-client-options">
          {suggestions.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </datalist>
        {unknownKey && (
          <p data-testid="unknown-key-hint" className="text-sm text-steel">
            No API key with this name was found; it will be saved anyway.
          </p>
        )}
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={saving}>Cancel</Button>
          <Button onClick={save} disabled={saving}>{saving ? 'Saving...' : 'Save clients'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
