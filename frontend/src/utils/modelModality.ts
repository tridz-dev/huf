import { Settings } from 'lucide-react';

export function parseModalityBadges(modalities?: string): string[] {
  if (!modalities?.trim()) return ['Text'];
  return modalities.split(',').map((m) => m.trim()).filter(Boolean);
}

/** True when Decision is the only modality, so the model cannot be used for chat. */
export function isDecisionOnly(modalities?: string): boolean {
  if (!modalities?.trim()) return false;
  const mods = parseModalityBadges(modalities);
  return mods.length === 1 && mods[0] === 'Decision';
}

/** Extra card action that opens the deployment settings for Decision-only models. */
export function decisionDeploymentActions(decisionOnly: boolean) {
  if (!decisionOnly) return [];
  return [
    {
      icon: Settings,
      label: 'Configure deployment',
      onClick: () => {
        window.location.href = '/decision-models';
      },
      variant: 'ghost' as const,
    },
  ];
}

export function modalityFilter(
  value: string | undefined,
  modalities: string[],
  onChange: (value: string) => void,
) {
  return {
    label: 'Modality',
    value: value || 'all',
    options: [{ label: 'All modalities', value: 'all' }, ...modalities.map((m) => ({ label: m, value: m }))],
    onChange,
  };
}
