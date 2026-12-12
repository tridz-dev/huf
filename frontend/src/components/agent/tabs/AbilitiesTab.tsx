/**
 * AbilitiesTab (AF-3, composition state 4): Knowledge + Actions as ToggleRow
 * lists, and a collapsed "Skills, MCP servers, procedures" group, then Decision policies as their own visible section.
 *
 * Switch semantics (the data model has no per-row `enabled` except on MCP):
 *  - MCP row: switch = Agent MCP Server.enabled (onToggleMCP).
 *  - Tool row: no enabled flag exists, so switch = attached or not. It is
 *    always on for a listed row; switching it off calls onRemoveTool.
 *  - Knowledge row: switch = Agent Knowledge.enabled (Turn off keeps the link); Remove is its own button.
 *
 * Capability map (every capability of the old tabs stays reachable):
 *  Add tool modal / create tool (inside the modal) -> "Add tool" -> onAddTools
 *  Edit tool -> row menu "Edit" -> onEditTool;  Remove -> menu/switch
 *  Connect / create MCP -> "Connect a tool server" -> onAddMCP;  Sync -> row menu -> onSyncMCP
 *  Add / edit / remove knowledge -> onAddKnowledge / onEditKnowledge / onRemoveKnowledge
 *  Create knowledge source -> "Create a new source" -> onCreateKnowledge
 *  Knowledge mode (Mandatory = Always include, Optional = Search when relevant)
 *     -> row menu "Change mode" dialog with PresetSelector -> onKnowledgeModeChange
 *  Skills (add/mode/priority/description/remove) -> SkillsTab inside the advanced group
 *  Procedures -> ProcedureBindingsTab inside the advanced group
 */
import { Edit, ExternalLink, Plug, Plus, RefreshCw, Trash2 } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { FormSection } from '@/components/builder';
import { OverflowMenu, SettingsAdvanced } from '@/components/patterns';
import { ToggleRow } from '@/components/builder';
import type { AgentKnowledgeRow, AgentToolFunctionRef } from '@/types/agent.types';
import type { MCPServerRef } from '@/services/mcpApi';
import type { AgentSkillRow } from '@/types/skill.types';
import { getToolIconForType } from '../../tools/toolIconMap';
import { SkillsTab } from '../SkillsTab';
import { ProcedureBindingsTab } from '../ProcedureBindingsTab';
import { AgentDecisionBindings } from '@/components/decision/AgentDecisionBindings';
import type { AgentDecisionBindingRow } from '@/components/decision/DecisionBindingControl';
import { KnowledgeSection, type KnowledgeStatus } from './KnowledgeSection';
import type { InheritedKnowledge } from '../knowledge/useInheritedKnowledge';

export { knowledgeModeLabel, type KnowledgeState, type KnowledgeStatus } from './KnowledgeSection';

export interface AbilitiesTabProps {
  knowledgeSources: AgentKnowledgeRow[];
  /** Keyed by AgentKnowledgeRow.knowledge_source. Missing = no status line. */
  knowledgeStatus?: Record<string, KnowledgeStatus>;
  /** Sources the agent gets through its skills (read-only). */
  inheritedKnowledge?: InheritedKnowledge[];
  agentTokenCap?: number;
  /** Turn a link off/on without removing it. */
  onToggleKnowledge?: (index: number, enabled: boolean) => void;
  onAddKnowledge: () => void;
  onEditKnowledge: (index: number) => void;
  onRemoveKnowledge: (index: number) => void;
  onCreateKnowledge?: () => void;
  onKnowledgeModeChange?: (index: number, mode: AgentKnowledgeRow['mode']) => void;

  selectedTools: AgentToolFunctionRef[];
  onAddTools: () => void;
  onRemoveTool: (toolId: string) => void;
  onEditTool?: (toolId: string) => void;
  mcpServers?: MCPServerRef[];
  onAddMCP?: () => void;
  onRemoveMCP?: (serverId: string) => void;
  onToggleMCP?: (serverId: string, enabled: boolean) => void;
  onSyncMCP?: (serverId: string) => void;
  mcpLoading?: boolean;
  /** System agent + non-admin: tool attach/detach read-only. */
  locked?: boolean;

  skills: AgentSkillRow[];
  skillOptions: { value: string; label: string; subtitle?: string }[];
  onSkillsChange: (skills: AgentSkillRow[]) => void;
  /** Procedure bindings need a saved agent. */
  agentId?: string;
  decisionBindings?: AgentDecisionBindingRow[];
  onDecisionBindingsChange?: (bindings: AgentDecisionBindingRow[]) => void;
}

const isOn = (v: boolean | number | undefined) => v === undefined || v === true || v === 1;

export function AbilitiesTab(p: AbilitiesTabProps) {
  const mcp = p.mcpServers ?? [];

  return (
    <div className="space-y-6">
      <KnowledgeSection
        knowledgeSources={p.knowledgeSources} knowledgeStatus={p.knowledgeStatus} inherited={p.inheritedKnowledge}
        agentTokenCap={p.agentTokenCap} onAdd={p.onAddKnowledge} onEdit={p.onEditKnowledge} onRemove={p.onRemoveKnowledge}
        onToggle={p.onToggleKnowledge} onCreate={p.onCreateKnowledge} onModeChange={p.onKnowledgeModeChange}
      />

      <FormSection
        title="Actions"
        description="Things it can do: tools and connected servers."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button asChild size="sm" variant="ghost"><Link to="/integrations"><ExternalLink className="mr-1.5 h-3.5 w-3.5" />Browse integrations</Link></Button>
            {p.onAddMCP && <Button type="button" size="sm" variant="outline" onClick={p.onAddMCP} disabled={p.mcpLoading}><Plug className="mr-1.5 h-4 w-4" />Connect a tool server</Button>}
            <Button type="button" size="sm" variant="outline" onClick={p.onAddTools} disabled={p.locked}><Plus className="mr-1.5 h-4 w-4" />Add tool</Button>
          </div>
        }
      >
        {p.selectedTools.length + mcp.length === 0 ? (
          <div className="rounded-lg border border-dashed border-line p-6 text-center">
            <p className="text-ui-text text-steel">No actions yet. Add tools to let it look up data, call APIs or use other agents.</p>
          </div>
        ) : (
          <div className="rounded-lg border border-line">
            {p.selectedTools.map((tool) => {
              const Icon = getToolIconForType(tool.types, tool.service, tool.tool_type);
              const name = tool.tool_name || tool.name;
              return (
                <ToggleRow
                  key={`tool-${tool.name}`}
                  icon={<Icon className="h-4 w-4" />}
                  title={name}
                  description={tool.description || undefined}
                  status="Attached"
                  statusTone="ready"
                  checked
                  disabled={p.locked}
                  onCheckedChange={(on) => { if (!on) p.onRemoveTool(tool.name); }}
                  actions={
                    <OverflowMenu label={`More actions for ${name}`} items={[
                      ...(p.onEditTool ? [{ label: 'Edit', icon: Edit, onSelect: () => p.onEditTool?.(tool.name) }] : []),
                      { label: 'Remove', icon: Trash2, destructive: true, separated: !!p.onEditTool, disabled: p.locked, onSelect: () => p.onRemoveTool(tool.name) },
                    ]} />
                  }
                />
              );
            })}
            {mcp.map((m) => {
              const serverOff = m.mcp_enabled !== undefined && !isOn(m.mcp_enabled);
              const name = m.server_name || m.mcp_server;
              return (
                <ToggleRow
                  key={`mcp-${m.name}`}
                  icon={<Plug className="h-4 w-4" />}
                  title={name}
                  description={[m.description, m.tool_count ? `${m.tool_count} tools` : ''].filter(Boolean).join(' · ') || m.server_url}
                  status={serverOff ? 'Server disabled' : isOn(m.enabled) ? 'Connected' : 'Off'}
                  statusTone={serverOff ? 'attention' : isOn(m.enabled) ? 'ready' : 'off'}
                  checked={isOn(m.enabled)}
                  disabled={p.mcpLoading || serverOff}
                  onCheckedChange={(on) => p.onToggleMCP?.(m.name, on)}
                  actions={
                    <OverflowMenu label={`More actions for ${name}`} items={[
                      { label: 'Sync tools', icon: RefreshCw, disabled: p.mcpLoading || serverOff, onSelect: () => p.onSyncMCP?.(m.name) },
                      { label: 'Remove', icon: Trash2, destructive: true, separated: true, disabled: p.mcpLoading, onSelect: () => p.onRemoveMCP?.(m.name) },
                    ]} />
                  }
                />
              );
            })}
          </div>
        )}
      </FormSection>

      <SettingsAdvanced label="Skills, MCP servers, procedures">
        <SkillsTab skills={p.skills} skillOptions={p.skillOptions} onChange={p.onSkillsChange} />
        <ProcedureBindingsTab agentId={p.agentId} />
      </SettingsAdvanced>

      {p.onDecisionBindingsChange && (
        <FormSection title="Decision policies" description="Optional. Bind a policy to a step to shadow-test it, advise the agent or enforce its answer.">
          <AgentDecisionBindings agentName={p.agentId} bindings={p.decisionBindings ?? []} onChange={p.onDecisionBindingsChange} locked={p.locked} />
        </FormSection>
      )}

    </div>
  );
}
