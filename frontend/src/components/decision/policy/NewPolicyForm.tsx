import { AlertTriangle, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import { HelperText } from '@/components/decision/HelperText';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { PURPOSE_OPTIONS, type DecisionPolicyDoc } from '@/components/decision/policy/policyEditorTypes';
import type { DecisionModel } from '@/services/decision/decisionApi';

interface NewPolicyFormProps {
  canAuthor: boolean;
  saving: boolean;
  models: DecisionModel[];
  templates: DecisionPolicyDoc[];
  templatesLoading: boolean;
  selectedTemplate: string | null;
  onApplyTemplate: (template: DecisionPolicyDoc) => void;
  name: string;
  onNameChange: (value: string) => void;
  purpose: string;
  onPurposeChange: (value: string) => void;
  model: string;
  onModelChange: (value: string) => void;
  description: string;
  onDescriptionChange: (value: string) => void;
  onCreate: () => void;
  onCancel: () => void;
}

/** The "New policy" form: optional template, name, purpose, default model and description. */
export function NewPolicyForm({
  canAuthor,
  saving,
  models,
  templates,
  templatesLoading,
  selectedTemplate,
  onApplyTemplate,
  name: newPolicyName,
  onNameChange: setNewPolicyName,
  purpose: newPurpose,
  onPurposeChange: setNewPurpose,
  model: newModel,
  onModelChange: setNewModel,
  description: newDescription,
  onDescriptionChange: setNewDescription,
  onCreate: handleCreate,
  onCancel,
}: NewPolicyFormProps) {
  return (
        <div className="max-w-xl space-y-5">
          {(templatesLoading || templates.length > 0) && (
            <div className="rounded-lg border border-line bg-panel p-4 space-y-2">
              <Label size="eyebrow">Start from a template</Label>
              <HelperText>
                Copy the purpose, model, description and questions from a seeded example policy,
                then adjust it. Optional — leave unselected to start blank.
              </HelperText>
              {templatesLoading ? (
                <div className="flex items-center gap-2 text-xs text-steel">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading templates...
                </div>
              ) : (
                <div className="flex flex-wrap gap-2 pt-1">
                  {templates.map((t) => (
                    <Button
                      key={t.name}
                      type="button"
                      variant={selectedTemplate === t.name ? 'default' : 'outline'}
                      size="sm"
                      onClick={() => onApplyTemplate(t)}
                      disabled={!canAuthor}
                    >
                      {t.policy_name || t.name}
                    </Button>
                  ))}
                </div>
              )}
            </div>
          )}

          <div>
            <Label htmlFor="policy-name">Policy name</Label>
            <Input
              id="policy-name"
              value={newPolicyName}
              onChange={(e) => setNewPolicyName(e.target.value)}
              placeholder="e.g. Support Urgency"
              className="mt-1.5"
              disabled={!canAuthor}
            />
            <HelperText className="mt-1.5">
              Shown wherever this policy can be picked — flows, agent bindings, automations.
            </HelperText>
          </div>

          <div>
            <Label htmlFor="policy-purpose">Purpose</Label>
            <Select value={newPurpose} onValueChange={setNewPurpose} disabled={!canAuthor}>
              <SelectTrigger id="policy-purpose" className="mt-1.5">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {PURPOSE_OPTIONS.map((p) => (
                  <SelectItem key={p} value={p}>
                    {p}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <HelperText className="mt-1.5">
              What kind of decision this policy is used for — helps surfaces suggest the right
              policy when binding one.
            </HelperText>
          </div>

          <div>
            <Label htmlFor="policy-model">Default model</Label>
            <Select value={newModel} onValueChange={setNewModel} disabled={!canAuthor}>
              <SelectTrigger id="policy-model" className="mt-1.5">
                <SelectValue placeholder="e.g. Jev 1.13" />
              </SelectTrigger>
              <SelectContent>
                {models.map((m) => (
                  <SelectItem key={m.name} value={m.name}>
                    {m.display_name || m.model_name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <HelperText className="mt-1.5">
              The decision model this policy asks by default. Can be changed later; bindings can
              also pin a different one.
            </HelperText>
          </div>

          <div>
            <Label htmlFor="policy-description">Description</Label>
            <Textarea
              id="policy-description"
              value={newDescription}
              onChange={(e) => setNewDescription(e.target.value)}
              rows={3}
              placeholder="e.g. Flags support tickets that need urgent attention."
              className="mt-1.5"
              disabled={!canAuthor}
            />
          </div>

          <div className="flex gap-2 pt-2">
            <Button variant="outline" onClick={onCancel} disabled={saving}>
              Cancel
            </Button>
            <Button onClick={handleCreate} disabled={!canAuthor || saving}>
              {saving && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
              Create policy
            </Button>
          </div>
          {!canAuthor && (
            <Alert variant="warning">
              <AlertTriangle className="h-4 w-4" />
              <AlertDescription>
                You need the "Author decision policies" capability to create a policy. Ask a
                Decision Runtime admin to grant it.
              </AlertDescription>
            </Alert>
          )}
        </div>
  );
}
