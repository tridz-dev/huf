import { useCallback, useEffect, useState } from 'react';
import type { UseFormReturn } from 'react-hook-form';
import { Loader2, RefreshCw, Server } from 'lucide-react';
import { toast } from 'sonner';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Switch } from '@/components/ui/switch';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import {
  FormField,
  FormItem,
  FormLabel,
  FormControl,
  FormMessage,
  FormDescription,
} from '@/components/ui/form';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Alert, AlertDescription } from '@/components/ui/alert';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { CategoryTab } from '@/components/category/CategoryTab';
import { McpLocalEditsAlert } from './McpLocalEditsAlert';
import { SkillPublishSection } from './SkillPublishSection';
import { AdvancedSettings } from '@/components/forms/AdvancedSettings';
import {
  SKILL_ADVANCED_FIELDS,
  mapDocToFormValues,
  type SkillFormValues,
} from '@/components/skills/skillFormSchema';
import type { CategoryDoc } from '@/services/categoryApi';
import { getSkill, refreshMcpSkill } from '@/services/skillApi';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { formatSize } from '@/components/knowledge/import/importHelpers';
import { cn } from '@/lib/utils';
import type { McpSkillRefreshResult, SkillDoc } from '@/types/skill.types';


type TextKey = Exclude<keyof SkillFormValues, 'auto_load' | 'publish_over_mcp' | 'published_clients'>;
type AnyForm = UseFormReturn<SkillFormValues>;

interface SkillGeneralTabProps {
  form: AnyForm;
  selectedCategory: CategoryDoc | null;
  onAddCategory: () => void;
  onRemoveCategory: () => void;
  onEditCategory: (category: CategoryDoc) => void;
}

function TextField({
  form,
  name,
  label,
  placeholder,
  help,
  readOnly,
}: {
  form: AnyForm;
  name: TextKey;
  label: string;
  placeholder?: string;
  help?: string;
  readOnly?: boolean;
}) {
  return (
    <FormField
      control={form.control}
      name={name}
      render={({ field }) => (
        <FormItem>
          <FormLabel>{label}</FormLabel>
          <FormControl>
            <Input placeholder={placeholder} readOnly={readOnly} {...field} />
          </FormControl>
          {help && <FormDescription>{help}</FormDescription>}
          <FormMessage />
        </FormItem>
      )}
    />
  );
}

function SelectField({
  form,
  name,
  label,
  options,
  disabled,
}: {
  form: AnyForm;
  name: TextKey;
  label: string;
  options: string[];
  disabled?: boolean;
}) {
  return (
    <FormField
      control={form.control}
      name={name}
      render={({ field }) => (
        <FormItem>
          <FormLabel>{label}</FormLabel>
          <Select onValueChange={field.onChange} value={field.value} disabled={disabled}>
            <FormControl>
              <SelectTrigger>
                <SelectValue placeholder={`Select ${label.toLowerCase()}`} />
              </SelectTrigger>
            </FormControl>
            <SelectContent>
              {options.map((o) => (
                <SelectItem key={o} value={o}>
                  {o}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <FormMessage />
        </FormItem>
      )}
    />
  );
}

const MODE_LABEL: Record<string, string> = {
  sep2640: 'Skills list',
  index: 'Index file',
  resources: 'Resource scan',
};

function DiffText({ text }: { text: string }) {
  return (
    <pre className="max-h-64 overflow-auto rounded-md bg-muted p-3 text-xs">
      {text.split('\n').map((line, i) => (
        <div
          key={i}
          className={cn(
            line.startsWith('+') && !line.startsWith('+++') && 'text-good',
            line.startsWith('-') && !line.startsWith('---') && 'text-destructive'
          )}
        >
          {line || ' '}
        </div>
      ))}
    </pre>
  );
}

function McpSourceCard({ form }: { form: AnyForm }) {
  const skillName = form.watch('skill_name');
  const formDirty = form.formState.isDirty;
  const [doc, setDoc] = useState<SkillDoc | null>(null);
  const [checking, setChecking] = useState(false);
  const [applying, setApplying] = useState(false);
  const [check, setCheck] = useState<McpSkillRefreshResult | null>(null);
  const [confirmForce, setConfirmForce] = useState(false);

  const load = useCallback(async () => {
    if (!skillName) return null;
    const fresh = await getSkill(skillName);
    setDoc(fresh);
    return fresh;
  }, [skillName]);

  useEffect(() => {
    load().catch(() => setDoc(null));
  }, [load]);

  const handleCheck = async () => {
    if (!skillName) return;
    setChecking(true);
    setCheck(null);
    try {
      const result = await refreshMcpSkill(skillName);
      setCheck(result);
      if (!result.changed) toast.success('This skill is up to date');
    } catch (error) {
      toast.error(getFrappeErrorMessage(error) || 'Could not check for updates');
    } finally {
      setChecking(false);
    }
  };

  const handleApply = async (force: boolean) => {
    if (!skillName) return;
    setApplying(true);
    try {
      const result = await refreshMcpSkill(skillName, 1, force ? 1 : 0);
      const fresh = await load();
      if (fresh) form.reset(mapDocToFormValues(fresh));
      setCheck(null);
      toast.success(
        result.reset_to_draft
          ? 'Update applied. The skill is back to Draft: review then activate.'
          : 'Update applied'
      );
    } catch (error) {
      toast.error(getFrappeErrorMessage(error) || 'Could not apply the update');
    } finally {
      setApplying(false);
      setConfirmForce(false);
    }
  };

  if (!doc) return null;
  const files = doc.skill_files || [];
  const diff = check?.diff;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Server className="h-4 w-4" />
          Source: MCP server {doc.source_mcp_server}
        </CardTitle>
        <CardDescription>
          Imported from the server as a snapshot. Agents never read it live from the server.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <dl className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[auto_1fr]">
          <dt className="text-muted-foreground">Skill address</dt>
          <dd className="break-all text-ink">{doc.source_url}</dd>
          {doc.discovery_mode && (
            <>
              <dt className="text-muted-foreground">Found by</dt>
              <dd>
                <Badge variant="pill-neutral">{MODE_LABEL[doc.discovery_mode] || doc.discovery_mode}</Badge>
              </dd>
            </>
          )}
          {doc.last_refreshed && (
            <>
              <dt className="text-muted-foreground">Last refreshed</dt>
              <dd className="text-ink">{doc.last_refreshed}</dd>
            </>
          )}
        </dl>

        {doc.status === 'Draft' && (
          <Alert variant="warning">
            <AlertDescription>Draft: review the instructions and files, then activate this skill.</AlertDescription>
          </Alert>
        )}

        <div className="space-y-2">
          <div className="text-sm font-medium text-ink">Supporting files</div>
          {files.length === 0 ? (
            <p className="text-sm text-muted-foreground">This skill has no supporting files.</p>
          ) : (
            <ul className="divide-y divide-border rounded-md border border-border text-sm">
              {files.map((f) => (
                <li key={f.file_path} className="flex items-center justify-between gap-4 px-3 py-2">
                  <span className="break-all text-ink">{f.file_path}</span>
                  <span className="shrink-0 text-muted-foreground">{formatSize(f.size ?? 0)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" variant="outline" onClick={handleCheck} disabled={checking || applying}>
            {checking ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <RefreshCw className="mr-2 h-4 w-4" />}
            Check for updates
          </Button>
          {check?.changed && !check.local_edits && (
            <Button type="button" onClick={() => handleApply(false)} disabled={applying || formDirty}>
              {applying && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
              Apply
            </Button>
          )}
          {check?.changed && check.local_edits && (
            <Button
              type="button"
              variant="destructive"
              onClick={() => setConfirmForce(true)}
              disabled={applying || formDirty}
            >
              Overwrite local edits and apply
            </Button>
          )}
        </div>
        {check?.changed && formDirty && (
          <p className="text-xs text-muted-foreground">Save or discard your changes before applying an update.</p>
        )}

        {check?.changed && check.local_edits && <McpLocalEditsAlert check={check} />}

        {check?.changed && diff && (
          <div className="space-y-3">
            <div className="text-sm font-medium text-ink">Changes on the server</div>
            <ul className="list-disc space-y-1 pl-5 text-sm text-ink">
              {diff.instructions_changed && <li>SKILL.md changed</li>}
              {diff.description_changed && <li>Description changed</li>}
              {diff.added.map((p) => (
                <li key={`a-${p}`}>Added: {p}</li>
              ))}
              {diff.removed.map((p) => (
                <li key={`r-${p}`}>Removed: {p}</li>
              ))}
              {diff.changed.map((p) => (
                <li key={`c-${p}`}>Changed: {p}</li>
              ))}
            </ul>
            {Object.entries(diff.diffs || {})
              .filter(([, text]) => text)
              .map(([path, text]) => (
                <details key={path}>
                  <summary className="cursor-pointer text-sm text-ink">{path}</summary>
                  <DiffText text={text} />
                </details>
              ))}
            {doc.status === 'Active' && (
              <p className="text-xs text-muted-foreground">
                Applying an update sends this skill back to Draft until you activate it again.
              </p>
            )}
          </div>
        )}

        <AlertDialog open={confirmForce} onOpenChange={setConfirmForce}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Overwrite local edits?</AlertDialogTitle>
              <AlertDialogDescription>
                The changes you made to this skill after importing it will be replaced by the server version. This
                cannot be undone.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel disabled={applying}>Cancel</AlertDialogCancel>
              <AlertDialogAction
                disabled={applying}
                onClick={(e) => {
                  e.preventDefault();
                  handleApply(true);
                }}
              >
                Overwrite and apply
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </CardContent>
    </Card>
  );
}

export function SkillGeneralTab({
  form,
  selectedCategory,
  onAddCategory,
  onRemoveCategory,
  onEditCategory,
}: SkillGeneralTabProps) {
  const errors = form.formState.errors;
  const advancedHasError = SKILL_ADVANCED_FIELDS.some((f) => !!errors[f]);

  const isMcp = form.watch('source_type') === 'MCP';
  // Lock the source fields only for a skill that was saved as MCP, so a new skill can still pick a type.
  const mcpLocked = form.formState.defaultValues?.source_type === 'MCP';

  return (
    <div className="space-y-4">
      {isMcp && <McpSourceCard form={form} />}
      <Card>
        <CardHeader>
          <CardTitle>General</CardTitle>
          <CardDescription>Basic skill configuration</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 sm:grid-cols-2">
          <TextField form={form} name="title" label="Title" placeholder="e.g. Email parser" />
          <CategoryTab
            itemLabel="skill"
            selectedCategory={selectedCategory}
            onAddCategory={onAddCategory}
            onRemoveCategory={onRemoveCategory}
            onEditCategory={onEditCategory}
          />
          <FormField
            control={form.control}
            name="description"
            render={({ field }) => (
              <FormItem className="sm:col-span-2">
                <FormLabel>Description</FormLabel>
                <FormControl>
                  <Textarea
                    placeholder="Short description shown in the UI and to agents"
                    className="min-h-[80px] resize-y"
                    {...field}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={form.control}
            name="instructions"
            render={({ field }) => (
              <FormItem className="sm:col-span-2">
                <FormLabel>Instructions</FormLabel>
                <FormControl>
                  <Textarea
                    placeholder="System prompt text injected when this skill is loaded"
                    className="min-h-[160px] resize-y"
                    {...field}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <AdvancedSettings hasError={advancedHasError} className="sm:col-span-2">
            <div className="grid gap-4 sm:grid-cols-2">
              <SelectField form={form} name="status" label="Status" options={['Draft', 'Active', 'Error', 'Disabled']} />
              <TextField form={form} name="version" label="Version" placeholder="1.0.0" />
              <TextField form={form} name="author" label="Author" placeholder="Author or organization" />
              <SelectField
                form={form}
                name="source_type"
                label="Source type"
                options={['Local', 'Git', 'Common Destination', 'App Provided', 'MCP']}
                disabled={mcpLocked}
              />
              <TextField
                form={form}
                name="provider_app"
                label="Provider app"
                placeholder="huf"
                help="Required for App Provided skills"
              />
              <TextField
                form={form}
                name="source_url"
                label="Source URL"
                placeholder="https://github.com/org/repo"
                help={
                  mcpLocked
                    ? 'Where this skill was imported from. It is fetched again when you refresh the skill.'
                    : 'Records where this skill came from (provenance). It is not fetched or synced.'
                }
                readOnly={mcpLocked}
              />
              <TextField form={form} name="source_path" label="Source path" placeholder="skills" />
              <TextField form={form} name="source_ref" label="Source ref" placeholder="main" />
              <FormField
                control={form.control}
                name="auto_load"
                render={({ field }) => (
                  <FormItem className="flex flex-row items-center justify-between rounded-lg border p-4 sm:col-span-2">
                    <div className="space-y-0.5">
                      <FormLabel className="text-base">Auto load</FormLabel>
                      <FormDescription>Load this skill automatically when attached</FormDescription>
                    </div>
                    <FormControl>
                      <Switch checked={field.value} onCheckedChange={field.onChange} />
                    </FormControl>
                  </FormItem>
                )}
              />
            </div>
          </AdvancedSettings>
        </CardContent>
      </Card>
      <SkillPublishSection form={form} />
    </div>
  );
}
