import { Cpu } from 'lucide-react';
import { EmptyState } from '@/components/dashboard';
import { Switch } from '@/components/ui/switch';
import type { DecisionModel } from '@/services/decision/decisionApi';

interface ModelsTabProps {
  models: DecisionModel[];
  loading: boolean;
  canAdmin: boolean;
  busy: string | null;
  onToggle: (model: DecisionModel, enabled: boolean) => void;
  onAdd: () => void;
}

/** "Default: <deployment>" for a model; empty when it has no usable default (the default belongs to one model, so there is no badge on the catalogue itself). */
export function defaultDeploymentLabel(m: Pick<DecisionModel, 'default_deployment' | 'deployments'>): string {
  if (!m.default_deployment) return '';
  const dep = (m.deployments || []).find((d) => d.name === m.default_deployment);
  return dep ? `Default: ${(dep.deployment_name || '').trim() || dep.provider || dep.name}` : '';
}

/** The Models tab: every decision model with an enable switch (admin only). */
export function ModelsTab({ models, loading, canAdmin, busy, onToggle, onAdd }: ModelsTabProps) {
  if (loading) return null;
  if (models.length === 0) {
    return (
      <EmptyState
        variant="create"
        icon={Cpu}
        title="No decision models"
        description="Add a deployment to create the model it serves."
        action={{ label: 'Add deployment', onClick: onAdd }}
      />
    );
  }
  return (
    <ul className="divide-y divide-line rounded border border-line">
      {models.map((m) => (
        <li key={m.name} className="flex items-center justify-between gap-3 px-4 py-3">
          <div className="min-w-0">
            <p className="truncate text-ink">{m.display_name || m.model_name}</p>
            <p className="truncate font-mono text-xs text-steel-soft">
              {m.model_key} · {(m.deployments || []).length} deployments
              {defaultDeploymentLabel(m) && ` · ${defaultDeploymentLabel(m)}`}
            </p>
          </div>
          <Switch
            checked={!!m.enabled}
            disabled={!canAdmin || busy === m.name}
            onCheckedChange={(v) => onToggle(m, v)}
            aria-label={`Enable ${m.display_name || m.model_name}`}
          />
        </li>
      ))}
    </ul>
  );
}
