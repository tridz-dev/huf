import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Combobox } from '@/components/ui/combobox';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Textarea } from '@/components/ui/textarea';
import type { Automation, AutomationConversationMode } from '@/types/automation.types';
import type { DecisionForm } from './useDecisionForm';

const CONVERSATION_MODES: AutomationConversationMode[] = ['New', 'Dedicated', 'No-UI'];

interface ActionTypeCardProps {
  actionType: string;
  onChange: (value: string) => void;
  runtimeEnabled: boolean;
}

export function ActionTypeCard({ actionType, onChange, runtimeEnabled }: ActionTypeCardProps) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Action</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-1.5">
          <Label>Action Type</Label>
          <RadioGroup value={actionType} onValueChange={onChange} className="flex gap-4">
            <div className="flex items-center gap-2">
              <RadioGroupItem value="Agent Run" id="action-run-agent" />
              <Label htmlFor="action-run-agent" className="cursor-pointer font-medium">
                Run an agent
              </Label>
            </div>
            {runtimeEnabled && (
              <div className="flex items-center gap-2">
                <RadioGroupItem value="Decision" id="action-decide" />
                <Label htmlFor="action-decide" className="cursor-pointer font-medium">
                  Decide
                </Label>
              </div>
            )}
          </RadioGroup>
          <p className="text-xs text-steel-soft">
            Run an agent to handle this automation, or use a Decision Policy to determine behavior.
          </p>
        </div>
      </CardContent>
    </Card>
  );
}

interface DecisionSetupCardProps {
  automation: Automation | null;
  form: DecisionForm;
}
export function DecisionSetupCard({ automation, form }: DecisionSetupCardProps) {
  const p = form;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Decision Setup</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-1.5">
          <Label>Policy</Label>
          <Combobox
            options={p.policyOptions}
            value={p.policy}
            onValueChange={p.setPolicy}
            placeholder="Select policy"
            searchPlaceholder="Search policies..."
            emptyText="No policy found."
          />
          <p className="text-xs text-steel-soft">
            The Decision Policy to run for determining automation behavior.
          </p>
        </div>
        <div className="space-y-1.5">
          <Label>State (optional)</Label>
          <Textarea
            className="min-h-[100px]"
            value={p.stateTemplate}
            onChange={(e) => p.setStateTemplate(e.target.value)}
            placeholder='{{ doc.subject }} {{ doc.description }}'
          />
          <p className="text-xs text-steel-soft">
            Optional Jinja template that renders state for the policy, using fields from the triggering document. Defaults to whitelisted fields JSON.
          </p>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label>Output Field</Label>
            <Input
              value={p.outputField}
              onChange={(e) => p.setOutputField(e.target.value)}
              placeholder="e.g. priority"
            />
            <p className="text-xs text-steel-soft">
              The field name on the document to write the decision result to.
            </p>
          </div>
          <div className="space-y-1.5">
            <Label>On Failure</Label>
            <Select value={p.onFailure} onValueChange={p.setOnFailure}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="Skip">Skip</SelectItem>
                <SelectItem value="Mark Error">Mark Error</SelectItem>
                <SelectItem value="Set Fallback Value">Set Fallback Value</SelectItem>
              </SelectContent>
            </Select>
            <p className="text-xs text-steel-soft">
              Skip leaves the field unchanged; Mark Error records failure; Set Fallback writes a specific value.
            </p>
          </div>
        </div>
        {p.onFailure === 'Set Fallback Value' && (
          <div className="space-y-1.5">
            <Label>Fallback Value</Label>
            <Input
              value={p.fallbackValue}
              onChange={(e) => p.setFallbackValue(e.target.value)}
              placeholder="e.g. low"
            />
            <p className="text-xs text-steel-soft">
              The value to write to the output field if the decision fails or has insufficient confidence.
            </p>
          </div>
        )}
        {automation && (
          <div className="rounded-lg bg-surface-secondary p-3 space-y-1 text-sm">
            <div className="font-medium text-foreground">
              Decisions so far: {automation.total_decision_calls || 0} calls, ${(automation.total_decision_cost || 0).toFixed(4)}
            </div>
            {automation.last_decision_call && (
              <div className="text-steel-soft">
                Last: <a href={`/app/decision-call/${automation.last_decision_call}`} className="text-primary hover:underline">{automation.last_decision_call}</a>
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

interface Option {
  value: string;
  label: string;
}

interface AgentSetupCardProps {
  agentOptions: Option[];
  agent: string;
  onAgentChange: (v: string) => void;
  instruction: string;
  onInstructionChange: (v: string) => void;
  modelOptions: Option[];
  modelOverride: string;
  onModelOverrideChange: (v: string) => void;
  conversationMode: AutomationConversationMode;
  onConversationModeChange: (v: AutomationConversationMode) => void;
}

export function AgentSetupCard(props: AgentSetupCardProps) {
  return (
      <Card>
        <CardHeader>
          <CardTitle>Agent Setup</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="space-y-1.5">
            <Label>Agent</Label>
            <Combobox
              options={props.agentOptions}
              value={props.agent}
              onValueChange={props.onAgentChange}
              placeholder="Select agent"
              searchPlaceholder="Search agents..."
              emptyText="No agent found."
            />
            <p className="text-xs text-steel-soft">
              The agent this automation runs as. Its default model will be used unless overridden below.
            </p>
          </div>
          <div className="space-y-1.5">
            <Label>Instruction</Label>
            <Textarea
              className="min-h-[120px]"
              value={props.instruction}
              onChange={(e) => props.onInstructionChange(e.target.value)}
              placeholder="What should the agent do when this automation runs?"
            />
            <p className="text-xs text-steel-soft">
              The task instruction sent to the agent. Jinja templates are supported.
            </p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label>Model override (optional)</Label>
              <Combobox
                options={props.modelOptions}
                value={props.modelOverride}
                onValueChange={props.onModelOverrideChange}
                placeholder="Agent default"
                searchPlaceholder="Search models..."
                emptyText="No model found."
              />
              <p className="text-xs text-steel-soft">
                Optional AI Model to use instead of the agent's default.
              </p>
            </div>
            <div className="space-y-1.5">
              <Label>Conversation mode</Label>
              <Select
                onValueChange={(v) => props.onConversationModeChange(v as AutomationConversationMode)}
                value={props.conversationMode}
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {CONVERSATION_MODES.map((m) => (
                    <SelectItem key={m} value={m}>
                      {m}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p className="text-xs text-steel-soft">
                New: fresh conversation each run; Dedicated: reuse one; No-UI: no visible conversation.
              </p>
            </div>
          </div>
        </CardContent>
      </Card>
  );
}
