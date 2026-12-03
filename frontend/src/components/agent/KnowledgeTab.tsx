import { Plus, BookOpen, Edit, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import type { AgentKnowledgeRow } from '@/types/agent.types';
import { DecisionBindingControl, type AgentDecisionBindingRow } from '@/components/decision/DecisionBindingControl';

interface KnowledgeTabProps {
  knowledgeSources: AgentKnowledgeRow[];
  onAdd: () => void;
  onEdit: (index: number) => void;
  onRemove: (index: number) => void;
  // Decision bindings props
  decisionBindings?: AgentDecisionBindingRow[];
  onUpdateDecisionBindings?: (bindings: AgentDecisionBindingRow[]) => void;
  onCreateNew?: () => void;
}

export function KnowledgeTab({
  knowledgeSources,
  onAdd,
  onEdit,
  onRemove,
  decisionBindings = [],
  onUpdateDecisionBindings,
  onCreateNew,
}: KnowledgeTabProps) {
  // Handle Decision Binding updates for RAG Filter
  const handleUpdateDecisionBinding = (surface: string, newBinding: AgentDecisionBindingRow | undefined) => {
    if (!onUpdateDecisionBindings) return;

    const updated = decisionBindings.filter((b) => b.surface !== surface);
    if (newBinding) {
      updated.push(newBinding);
    }
    onUpdateDecisionBindings(updated);
  };

  // Find binding for RAG Filter surface
  const ragFilterBinding = decisionBindings.find((b) => b.surface === 'RAG Filter');
  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between">
          <div>
            <CardTitle className="flex items-center gap-2">
              <BookOpen className="w-5 h-5" />
              Knowledge sources
            </CardTitle>
            <CardDescription>Knowledge sources this agent can access</CardDescription>
          </div>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="outline" onClick={onAdd} type="button">
              <Plus className="w-4 h-4 mr-2" />
              Add knowledge source
            </Button>
          </div>
        </div>
      </CardHeader>
      <CardContent>
        {knowledgeSources.length === 0 ? (
          <div className="text-center py-12 border border-dashed rounded-lg bg-paper-deep/20">
            <p className="font-body text-steel-soft mb-4">
              This agent has no knowledge yet. Add a source so it can answer from your documents.
            </p>
            <div className="flex items-center justify-center gap-2 flex-wrap">
              <Button onClick={onAdd} variant="outline" type="button">
                <Plus className="w-4 h-4 mr-2" />
                Add knowledge source
              </Button>
              {onCreateNew && (
                <Button onClick={onCreateNew} variant="ghost" type="button">
                  Create a new source
                </Button>
              )}
            </div>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {knowledgeSources.map((ks, index) => (
              <div
                key={ks.name || `ks-${index}`}
                className="group flex flex-col lg:flex-row h-full lg:items-start lg:justify-between gap-3 rounded-md border p-4 hover:bg-paper-deep transition-colors"
              >
                <div className="flex-1 min-w-0 flex items-start gap-3">
                  <div className="mt-0.5 rounded border bg-paper-deep/30 p-1.5 text-steel">
                    <BookOpen className="w-4 h-4" />
                  </div>
                  <div className="min-w-0 space-y-1 flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <h4 className="font-medium text-sm">{ks.knowledge_source}</h4>
                      <Badge
                        variant={ks.mode === 'Mandatory' ? 'default' : 'secondary'}
                        className="text-[10px] uppercase shrink-0"
                      >
                        {ks.mode}
                      </Badge>
                      {ks.priority > 0 && (
                        <Badge variant="outline" size="sm" className="shrink-0">
                          Priority {ks.priority}
                        </Badge>
                      )}
                    </div>
                    {ks.description && (
                      <p className="text-xs text-steel-soft line-clamp-2">
                        {ks.description}
                      </p>
                    )}
                    <div className="flex items-center gap-3 text-xs text-steel-soft pt-1">
                      <span>Max results: {ks.max_chunks}</span>
                      <span>Token budget: {ks.token_budget}</span>
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-1 mt-2 lg:mt-0 opacity-100 lg:opacity-0 lg:group-hover:opacity-100 transition-opacity">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => onEdit(index)}
                    title="Edit"
                  >
                    <Edit className="w-4 h-4" />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => onRemove(index)}
                    title="Remove"
                  >
                    <Trash2 className="w-4 h-4" />
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}

        {onUpdateDecisionBindings && (
          <DecisionBindingControl
            surface="RAG Filter"
            value={ragFilterBinding}
            onChange={(binding) => handleUpdateDecisionBinding('RAG Filter', binding)}
          />
        )}
      </CardContent>
    </Card>
  );
}
