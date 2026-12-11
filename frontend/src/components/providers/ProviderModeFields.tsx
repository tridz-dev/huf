import { useEffect, useState } from 'react';
import { CheckCircle2, Loader2, XCircle } from 'lucide-react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { testSubscriptionRuntimeConnection } from '@/services/subscription/runtimeApi';
import type { SubscriptionRuntimeProbeResult } from '@/services/subscription/runtimeApi';
import { SubscriptionRuntimeSelect } from './SubscriptionRuntimeSelect';
import type { ProviderModeFormFields, ProviderMode } from './providerMode';

interface ProviderModeFieldsProps {
  formData: ProviderModeFormFields;
  saving: boolean;
  onChange: (patch: Partial<ProviderModeFormFields>) => void;
}

/** Mode picker plus the fields that depend on it (API key and endpoint, or a subscription runtime). */
export function ProviderModeFields({ formData, saving, onChange }: ProviderModeFieldsProps) {
  const [testingRuntime, setTestingRuntime] = useState(false);
  const [runtimeTest, setRuntimeTest] = useState<SubscriptionRuntimeProbeResult | null>(null);

  useEffect(() => {
    setRuntimeTest(null);
  }, [formData.subscription_runtime, formData.provider_mode]);

  const handleTestRuntime = async () => {
    if (!formData.subscription_runtime) return;

    setTestingRuntime(true);
    try {
      const result = await testSubscriptionRuntimeConnection(formData.subscription_runtime);
      setRuntimeTest(result);
    } catch (error) {
      toast.error('Runtime test failed', {
        description: getFrappeErrorMessage(error),
        duration: 8000,
      });
      console.error(error);
    } finally {
      setTestingRuntime(false);
    }
  };

  return (
    <>
    <div className="space-y-2">
      <Label htmlFor="provider_mode">Provider Mode</Label>
      <Select
        value={formData.provider_mode}
        onValueChange={(value) =>
          onChange({ provider_mode: value as ProviderMode })
        }
      >
        <SelectTrigger id="provider_mode">
          <SelectValue placeholder="Select provider mode" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="API">API</SelectItem>
          <SelectItem value="Local Endpoint">Local Endpoint</SelectItem>
          <SelectItem value="Subscription CLI">Subscription CLI</SelectItem>
        </SelectContent>
      </Select>
    </div>

    {formData.provider_mode !== 'Subscription CLI' && (
      <>
        <div className="space-y-2">
          <Label htmlFor="api_key">
            {formData.is_local_llm ? 'API Key (optional for local)' : 'API Key'}
          </Label>
          <Input
            id="api_key"
            type="password"
            placeholder="Enter API key"
            value={formData.api_key}
            onChange={(e) => onChange({ api_key: e.target.value })}
          />
        </div>

        <div className="flex items-center space-x-2">
          <Checkbox
            id="is_local_llm"
            checked={formData.is_local_llm}
            onCheckedChange={(checked) =>
              onChange({ is_local_llm: checked === true })
            }
          />
          <Label htmlFor="is_local_llm" weight="normal" className="cursor-pointer">
            Is local LLM (self-hosted endpoint)
          </Label>
        </div>

        <div className="space-y-2">
          <Label htmlFor="api_base_url">
            API Base URL
            {formData.is_local_llm && <span className="text-destructive"> *</span>}
          </Label>
          <Input
            id="api_base_url"
            type="text"
            placeholder={
              formData.is_local_llm
                ? 'http://host.docker.internal:11434'
                : 'Leave blank to use the provider default (e.g. https://api.openai.com/v1)'
            }
            value={formData.api_base_url}
            onChange={(e) => onChange({ api_base_url: e.target.value })}
          />
          {!formData.is_local_llm && (
            <p className="text-xs text-muted-foreground">
              Only needed for a custom or self-hosted endpoint (Azure, Moonshot, a LiteLLM proxy, etc.).
            </p>
          )}
        </div>
      </>
    )}

    {formData.provider_mode === 'Subscription CLI' && (
      <div className="space-y-4">
        <SubscriptionRuntimeSelect
          value={formData.subscription_runtime}
          onChange={(subscription_runtime) =>
            onChange({ subscription_runtime })
          }
          required
        />

        <div className="flex items-center gap-2">
          <Label weight="normal">Billing Mode:</Label>
          <Badge variant="secondary">Subscription</Badge>
        </div>

        <div className="space-y-3 rounded-md border p-3">
          <div className="flex items-center justify-between gap-2">
            <Label>Runtime</Label>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleTestRuntime}
              disabled={testingRuntime || saving || !formData.subscription_runtime}
            >
              {testingRuntime ? (
                <>
                  <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                  Testing...
                </>
              ) : (
                'Test Runtime'
              )}
            </Button>
          </div>
          {runtimeTest && (
            <div className="space-y-2 text-sm">
              <div className="flex items-start gap-2">
                {runtimeTest.success ? (
                  <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0 text-good" />
                ) : (
                  <XCircle className="w-4 h-4 mt-0.5 shrink-0 text-destructive" />
                )}
                <div className="min-w-0">
                  <span className={runtimeTest.success ? 'text-good' : 'text-destructive'}>
                    {runtimeTest.success ? 'Runtime reachable' : 'Runtime unreachable'}
                  </span>
                  {runtimeTest.error && (
                    <p className="text-xs text-destructive break-words">{runtimeTest.error}</p>
                  )}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-1 pl-6">
                {runtimeTest.version && (
                  <Badge variant="secondary" size="sm">
                    Version {runtimeTest.version}
                  </Badge>
                )}
                <Badge variant={runtimeTest.authenticated ? 'secondary' : 'outline'} size="sm">
                  {runtimeTest.authenticated ? 'Authenticated' : 'Not authenticated'}
                </Badge>
              </div>
            </div>
          )}
        </div>
      </div>
    )}
    </>
  );
}
