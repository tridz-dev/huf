import { useCallback, useEffect, useState } from 'react';
import type { UseFormReturn } from 'react-hook-form';
import { Loader2, Lock, Plus, X } from 'lucide-react';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { NativeSelect } from '@/components/ui/select';
import { Switch } from '@/components/ui/switch';
import type { SkillFormValues } from '@/components/skills/skillFormSchema';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { getSkill, previewSkillMd } from '@/services/skillApi';
import type { SkillDoc, SkillMdPreview, SkillPublishedClient } from '@/types/skill.types';

type Form = UseFormReturn<SkillFormValues>;
type ClientType = SkillPublishedClient['client_type'];

// Only these can ever be matched: the endpoint knows a caller as a Huf API key or as an OAuth client.
// ('External Agent Connection' exists on the record but never matches, so it is not offered.)
type OfferedClientType = Exclude<ClientType, 'External Agent Connection'>;
const CLIENT_TYPES: OfferedClientType[] = ['Huf API Key', 'OAuth Client'];
const CLIENT_REF_HELP: Record<OfferedClientType, string> = {
  'Huf API Key': 'The API key id',
  'OAuth Client': 'The OAuth client id',
};

/** A skill read from an app's skills/ folder: its content comes from files, not from this form. */
function isFileBacked(sourceType?: string | null, sourcePath?: string | null): boolean {
  return sourceType === 'App Provided' && (sourcePath || '').startsWith('skills/');
}

/** Plain-language reason the toggle cannot be turned on, or null when it can. */
function publishDisabledReason(
  doc: Partial<SkillDoc> | null,
  sourceType: string,
  status: string
): string | null {
  if (sourceType === 'MCP') {
    return 'Skills imported from an MCP server cannot be published. Convert the skill to a local one and rewrite its instructions first.';
  }
  if (status !== 'Active') {
    return 'Only Active skills can be published. Set the status to Active and save first.';
  }
  if (doc?.files_incomplete) {
    return 'Some files in this app skill could not be stored (binary, too large or path too long), so it cannot be published.';
  }
  if (doc?.converted_from_mcp && !doc.confirm_publish_converted) {
    return 'This skill was converted from an MCP import. A System Manager must confirm publishing it on the Skill record first.';
  }
  return null;
}

function ClientAllowlist({ form }: { form: Form }) {
  const clients = form.watch('published_clients');
  const [clientType, setClientType] = useState<OfferedClientType>(CLIENT_TYPES[0]);
  const [clientRef, setClientRef] = useState('');
  const ref = clientRef.trim();
  const duplicate = clients.some((c) => c.client_type === clientType && c.client_ref.trim() === ref);

  const set = (next: SkillFormValues['published_clients']) =>
    form.setValue('published_clients', next, { shouldDirty: true });
  const add = () => {
    if (!ref || duplicate) return;
    set([...clients, { client_type: clientType, client_ref: ref }]);
    setClientRef('');
  };

  return (
    <div className="space-y-3">
      <div>
        <div className="text-sm font-medium text-ink">Allowed MCP clients</div>
        <p className="text-sm text-muted-foreground">
          Only the clients listed here can see this skill. With an empty list, no client can see it, even
          though publishing is on.
        </p>
      </div>
      {clients.length === 0 ? (
        <Alert variant="warning">
          <AlertDescription>No clients are allowed yet, so this skill is not visible to anyone.</AlertDescription>
        </Alert>
      ) : (
        <ul className="divide-y divide-border rounded-md border border-border text-sm">
          {clients.map((c, i) => (
            <li key={`${c.client_type}:${c.client_ref}`} className="flex items-center justify-between gap-3 px-3 py-2">
              <span className="min-w-0 break-all text-ink">
                <span className="text-muted-foreground">{c.client_type}: </span>
                {c.client_ref}
              </span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                aria-label={`Remove ${c.client_ref}`}
                onClick={() => set(clients.filter((_, j) => j !== i))}
              >
                <X className="h-4 w-4" />
              </Button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-end gap-2">
        <div className="space-y-1">
          <Label htmlFor="skill-client-type">Client type</Label>
          <NativeSelect
            id="skill-client-type"
            value={clientType}
            onChange={(e) => setClientType(e.target.value as OfferedClientType)}
          >
            {CLIENT_TYPES.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="min-w-0 flex-1 space-y-1">
          <Label htmlFor="skill-client-ref">Client</Label>
          <Input
            id="skill-client-ref"
            value={clientRef}
            placeholder={CLIENT_REF_HELP[clientType]}
            onChange={(e) => setClientRef(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault();
                add();
              }
            }}
          />
        </div>
        <Button type="button" variant="outline" disabled={!ref || duplicate} onClick={add}>
          <Plus className="mr-2 h-4 w-4" />
          Add client
        </Button>
      </div>
      {duplicate && <p className="text-xs text-muted-foreground">That client is already on the list.</p>}
    </div>
  );
}

function SkillMdPreviewPanel({ skillName }: { skillName: string }) {
  const [preview, setPreview] = useState<SkillMdPreview | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      setPreview(await previewSkillMd(skillName));
    } catch (e) {
      setPreview(null);
      setError(getFrappeErrorMessage(e) || 'Could not build the preview');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm font-medium text-ink">SKILL.md preview</div>
        <Button type="button" variant="outline" onClick={load} disabled={loading}>
          {loading && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
          {preview ? 'Refresh preview' : 'Preview SKILL.md'}
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">Shows the last saved version of this skill, not unsaved edits.</p>
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {preview && (
        <>
          {preview.blockers.length > 0 && (
            <Alert variant="warning">
              <AlertDescription>
                <div>This skill cannot be published yet:</div>
                <ul className="list-disc pl-5">
                  {preview.blockers.map((b) => (
                    <li key={b}>{b}</li>
                  ))}
                </ul>
              </AlertDescription>
            </Alert>
          )}
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-md bg-muted p-3 text-xs text-ink">
            {preview.skill_md}
          </pre>
        </>
      )}
    </div>
  );
}

export function SkillPublishSection({ form }: { form: Form }) {
  const skillName = form.watch('skill_name') || '';
  const sourceType = form.watch('source_type');
  const status = form.watch('status');
  const published = form.watch('publish_over_mcp');
  const [doc, setDoc] = useState<SkillDoc | null>(null);

  const load = useCallback(async () => {
    if (!skillName) return;
    setDoc(await getSkill(skillName));
  }, [skillName]);

  useEffect(() => {
    load().catch(() => setDoc(null));
  }, [load]);

  // Content comes from the app's files, but publishing is an admin setting the server accepts for these
  // skills too, so only the badge and the note change; the switch and the client list stay editable.
  const fileBacked = isFileBacked(doc?.source_type, doc?.source_path);
  const reason = publishDisabledReason(doc, sourceType, status);
  // A skill that is already published can always be switched off, whatever blocks publishing it now.
  const toggleDisabled = !!reason && !published;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          Publish over MCP
          {fileBacked && (
            <Badge variant="pill-neutral" className="gap-1">
              <Lock className="h-3 w-3" />
              From app folder (read-only)
            </Badge>
          )}
        </CardTitle>
        <CardDescription>
          Let other agents read this skill from this site's MCP endpoint as a SKILL.md.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {fileBacked && (
          <p className="text-sm text-muted-foreground">
            This skill's content is read from an app's skills folder. Change it by editing the files in that
            app; publishing and the allowed clients can still be changed here.
          </p>
        )}
        <div className="flex items-center justify-between gap-4 rounded-lg border p-4">
          <div className="space-y-0.5">
            <Label htmlFor="skill-publish-toggle" className="text-base">
              Publish over MCP
            </Label>
            {reason && <p className="text-sm text-muted-foreground">{reason}</p>}
          </div>
          <Switch
            id="skill-publish-toggle"
            checked={published}
            disabled={toggleDisabled}
            onCheckedChange={(v) => form.setValue('publish_over_mcp', v, { shouldDirty: true })}
          />
        </div>
        {published && <ClientAllowlist form={form} />}
        {skillName ? (
          <SkillMdPreviewPanel key={skillName} skillName={skillName} />
        ) : (
          <p className="text-sm text-muted-foreground">Save the skill to preview its SKILL.md.</p>
        )}
      </CardContent>
    </Card>
  );
}
