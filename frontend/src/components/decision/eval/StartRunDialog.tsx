import { formatVersion } from '@/components/decision/policy/versionFormat';
import { isUsableDeployment } from '@/components/decision/policy/deploymentRow';
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { NativeSelect } from '@/components/ui/select';
import { db } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import { startEvalRun } from '@/services/decision/decisionEvalApi';

interface DeploymentOption {
  name: string;
  deployment_name?: string;
  enabled?: 0 | 1;
  health_status?: string;
}

interface VersionOption {
  version_number: number;
  status: string;
}

const MAX_DEPLOYMENTS = 5;

interface StartRunDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  evalSet: string;
  policy: string;
  caseCount: number;
  disabledReason?: string | null;
}

/** Pick deployments (1 to 5) and a policy version, then start a run. */
export function StartRunDialog({ open, onOpenChange, evalSet, policy, caseCount, disabledReason }: StartRunDialogProps) {
  const navigate = useNavigate();
  const [deployments, setDeployments] = useState<DeploymentOption[]>([]);
  const [versions, setVersions] = useState<VersionOption[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [version, setVersion] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    db.getDocList(doctype['Decision Deployment'], {
      fields: ['name', 'deployment_name', 'enabled', 'health_status'],
      filters: [['enabled', '=', 1]],
      limit: 200,
    })
      .then((rows) => setDeployments((rows as DeploymentOption[]).filter((r) => isUsableDeployment({ enabled: r.enabled ?? 1, health_status: r.health_status ?? '' }))))
      .catch(() => setDeployments([]));
    db.getDocList(doctype['Decision Policy Version'], {
      fields: ['version_number', 'status'],
      filters: [
        ['policy', '=', policy],
        ['status', 'in', ['Published', 'Retired']],
      ],
      orderBy: { field: 'version_number', order: 'desc' },
      limit: 50,
    })
      .then((rows) => setVersions(rows as VersionOption[]))
      .catch(() => setVersions([]));
  }, [open, policy]);

  const toggle = (name: string, checked: boolean) =>
    setPicked((prev) => (checked ? [...prev, name].slice(0, MAX_DEPLOYMENTS) : prev.filter((n) => n !== name)));

  const calls = caseCount * picked.length;

  const start = async () => {
    setBusy(true);
    try {
      const run = await startEvalRun(evalSet, picked, version ? Number(version) : undefined);
      toast.success('Evaluation started');
      onOpenChange(false);
      navigate(`/decision-evals/runs/${run}`);
    } catch {
      // handleFrappeError already surfaced the message.
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Run evaluation</DialogTitle>
          <DialogDescription>
            Every case is sent to each deployment you pick. Real deployments may bill per call. Nothing is applied to agents or flows.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <fieldset className="space-y-2">
            <legend className="text-ui-text font-medium text-ink">Deployments (up to {MAX_DEPLOYMENTS})</legend>
            {deployments.length === 0 && <p className="text-meta text-steel">No working deployments found. Enable or fix one on the Decision models page first.</p>}
            <ul className="max-h-48 space-y-1 overflow-y-auto">
              {deployments.map((d) => {
                const checked = picked.includes(d.name);
                return (
                  <li key={d.name}>
                    <Label className="flex cursor-pointer items-center gap-2 text-ui-text">
                      <Checkbox
                        checked={checked}
                        disabled={!checked && picked.length >= MAX_DEPLOYMENTS}
                        onCheckedChange={(v) => toggle(d.name, v === true)}
                        aria-label={`Use deployment ${d.name}`}
                      />
                      <span className="font-mono">{d.name}</span>
                      {d.deployment_name && <span className="text-steel">{d.deployment_name}</span>}
                    </Label>
                  </li>
                );
              })}
            </ul>
          </fieldset>
          <div className="space-y-1.5">
            <Label htmlFor="run-version">Policy version</Label>
            <NativeSelect id="run-version" value={version} onChange={(e) => setVersion(e.target.value)}>
              <option value="">Current published version</option>
              {versions.map((v) => (
                <option key={v.version_number} value={v.version_number}>
                  {formatVersion(v.version_number)} ({v.status})
                </option>
              ))}
            </NativeSelect>
          </div>
          <p className="text-ui-text text-steel" data-testid="run-estimate">
            <span className="font-mono text-ink">{calls}</span> calls ({caseCount} cases × {picked.length} deployments)
          </p>
          {disabledReason && (
            <p role="alert" className="text-ui-text text-destructive">
              {disabledReason}
            </p>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={() => void start()} disabled={busy || picked.length === 0 || caseCount === 0 || Boolean(disabledReason)}>
            {busy ? 'Starting' : 'Start run'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
