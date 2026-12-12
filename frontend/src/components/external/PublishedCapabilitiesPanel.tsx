import { useState } from 'react';
import { Plus, Trash2, Users } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Switch } from '@/components/ui/switch';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { ResourceBoundary } from '@/components/ui/resource-state';
import { useResource } from '@/hooks/useResource';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import {
  deleteCapability, getCapability, invalidateCapabilityData, listCapabilities, setCapabilityEnabled,
  type PublishedCapability, type PublishingStatus,
} from '@/services/external/capabilityApi';
import { summarizeSchema } from './schemaUtils';
import { PublishCapabilityDialog } from './PublishCapabilityDialog';
import { CapabilityClientsDialog } from './CapabilityClientsDialog';

interface Props {
  status: PublishingStatus;
}

export function PublishedCapabilitiesPanel({ status }: Props) {
  const resource = useResource(['mcp-capabilities', 'list'], listCapabilities, { staleWhileRevalidate: false, ttlMs: 0 });
  const refresh = () => {
    invalidateCapabilityData();
    return resource.refetch().catch(() => undefined);
  };
  const [publishOpen, setPublishOpen] = useState(false);
  const [clientsFor, setClientsFor] = useState<PublishedCapability | null>(null);
  const [toDelete, setToDelete] = useState<PublishedCapability | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const run = async (name: string, work: () => Promise<void>, ok?: string) => {
    setBusy(name);
    try {
      await work();
      if (ok) toast.success(ok);
      await refresh();
    } catch (e) {
      toast.error(getFrappeErrorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  const openClients = async (cap: PublishedCapability) => {
    try {
      setClientsFor(await getCapability(cap.name));
    } catch (e) {
      toast.error(getFrappeErrorMessage(e));
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm text-steel">
          Procedures, flows, agents and knowledge sources that external MCP clients can discover and call.
        </p>
        {status.can_manage && (
          <Button onClick={() => setPublishOpen(true)}><Plus className="mr-2 h-4 w-4" />Publish capability</Button>
        )}
      </div>
      <ResourceBoundary
        resource={resource}
        errorTitle="Could not load published capabilities"
        empty={{ title: 'Nothing published yet', description: 'Publish a procedure, flow, agent or knowledge source to let external clients use it.' }}
      >
        {(rows) => (
          <div className="overflow-x-auto rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Capability</TableHead>
                  <TableHead>Kind</TableHead>
                  <TableHead>Approval</TableHead>
                  <TableHead>Input</TableHead>
                  <TableHead>Output</TableHead>
                  <TableHead>Enabled</TableHead>
                  <TableHead className="text-right">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((cap) => (
                  <TableRow key={cap.name} data-testid={`capability-row-${cap.capability_key}`}>
                    <TableCell>
                      <div className="font-medium">{cap.title}</div>
                      <div className="font-mono text-xs text-steel">{cap.capability_key}</div>
                      <div className="text-xs text-steel">{cap.target_name}</div>
                    </TableCell>
                    <TableCell><Badge variant="outline">{cap.target_type}</Badge></TableCell>
                    <TableCell>
                      {cap.requires_approval === 'Never'
                        ? <Badge variant="secondary">Not required</Badge>
                        : <Badge variant="pill-warning">Required</Badge>}
                    </TableCell>
                    <TableCell className="text-sm">{summarizeSchema(cap.input_schema)}</TableCell>
                    <TableCell className="text-sm">{summarizeSchema(cap.output_schema)}</TableCell>
                    <TableCell>
                      <Switch
                        aria-label={`${cap.enabled ? 'Disable' : 'Enable'} ${cap.capability_key}`}
                        checked={!!cap.enabled}
                        disabled={!status.can_manage || busy === cap.name}
                        onCheckedChange={(on) =>
                          run(cap.name, () => setCapabilityEnabled(cap.name, on), on ? 'Capability enabled' : 'Capability disabled')
                        }
                      />
                    </TableCell>
                    <TableCell className="text-right">
                      <Button variant="ghost" size="sm" onClick={() => openClients(cap)} aria-label={`Clients for ${cap.capability_key}`}>
                        <Users className="mr-1 h-4 w-4" />Clients
                      </Button>
                      {status.can_manage && (
                        <Button variant="ghost" size="icon" aria-label={`Delete ${cap.capability_key}`} onClick={() => setToDelete(cap)}>
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </ResourceBoundary>

      <PublishCapabilityDialog
        open={publishOpen}
        onOpenChange={setPublishOpen}
        onPublished={() => void refresh()}
      />
      <CapabilityClientsDialog
        capability={clientsFor}
        onOpenChange={(open) => !open && setClientsFor(null)}
        onSaved={() => void refresh()}
      />
      <AlertDialog open={!!toDelete} onOpenChange={(open) => !open && setToDelete(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete "{toDelete?.capability_key}"?</AlertDialogTitle>
            <AlertDialogDescription>
              External clients lose access to it immediately. The source itself is not changed. This cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              onClick={() => {
                const target = toDelete;
                setToDelete(null);
                if (target) void run(target.name, () => deleteCapability(target.name), 'Capability deleted');
              }}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
