import { useEffect, useState } from 'react';
import { Save } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';
import { Label } from '@/components/ui/label';
import { HelperText } from '@/components/decision/HelperText';
import { getAgentSettings, updateAgentSettings, type AgentSettingsDoc } from '@/services/agentSettingsApi';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { toast } from '@/lib/toast';

const DEFAULT_SHADOW_RATE = 120;

/** Turns Decision Runtime on or off for the whole site and sets the shadow-call limit. Off by default. */
export function DecisionRuntimeSettingsCard() {
  const [settings, setSettings] = useState<AgentSettingsDoc | undefined>();
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    getAgentSettings()
      .then(setSettings)
      .catch((error) => toast.error(getFrappeErrorMessage(error) || 'Could not load the Decision Runtime settings'));
  }, []);

  const handleSave = async () => {
    if (!settings) return;
    setSaving(true);
    try {
      await updateAgentSettings({
        decision_runtime_enabled: settings.decision_runtime_enabled ? 1 : 0,
        decision_shadow_rate_per_minute: settings.decision_shadow_rate_per_minute || DEFAULT_SHADOW_RATE,
      });
      toast.success('Decision Runtime settings saved');
    } catch (error) {
      toast.error(getFrappeErrorMessage(error) || 'Could not save the Decision Runtime settings');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card className="mt-6" data-testid="settings-decision-runtime">
      <CardHeader>
        <CardTitle>Decision Runtime</CardTitle>
        <CardDescription>Turn on policy-based decisions for this site and set how many test calls may run.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <div className="flex flex-row items-center justify-between rounded-md border p-4">
          <div className="space-y-0.5 pr-4 flex-1">
            <Label htmlFor="decision-runtime-enabled" className="text-base">Decision Runtime enabled</Label>
            <HelperText>
              When off, decision policies are skipped and no decision calls are made. Flows follow their uncertain path.
            </HelperText>
          </div>
          <Switch
            id="decision-runtime-enabled"
              checked={settings?.decision_runtime_enabled === 1}
              disabled={!settings}
              onCheckedChange={(checked) =>
                setSettings((current) => (current ? { ...current, decision_runtime_enabled: checked ? 1 : 0 } : current))
              }
            />
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="decision-shadow-rate">Shadow calls per minute</Label>
            <Input
              id="decision-shadow-rate"
              type="number"
              placeholder={String(DEFAULT_SHADOW_RATE)}
              value={settings?.decision_shadow_rate_per_minute || DEFAULT_SHADOW_RATE}
              disabled={!settings}
              onChange={(e) =>
                setSettings((current) =>
                  current
                    ? { ...current, decision_shadow_rate_per_minute: parseInt(e.target.value, 10) || DEFAULT_SHADOW_RATE }
                    : current,
                )
              }
            />
          <HelperText>
            The most test calls allowed per minute across the site. Test calls show a policy's effect without changing live results.
          </HelperText>
        </div>

        <div className="flex justify-end">
          <Button onClick={handleSave} disabled={saving || !settings}>
            <Save className="mr-2 h-4 w-4" />
            Save Decision Runtime settings
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
