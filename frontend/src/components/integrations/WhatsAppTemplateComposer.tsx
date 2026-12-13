import { useState } from 'react';
import { Plus, SendHorizontal, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  buildTemplateComponents,
  sendWhatsAppTemplatePreview,
  type WhatsAppTemplateParam,
} from '@/services/whatsappTemplateApi';
import { getFrappeErrorMessage } from '@/lib/frappe-error';

interface WhatsAppTemplateComposerProps {
  /** Integration Settings record supplying phone_number_id/access_token, if any is connected. */
  integrationSettings?: string;
}

let nextParamId = 0;

/**
 * GW-36 (UI-only half): template-selection UI for WhatsApp — a template name
 * field plus a structured, add/remove list of parameter rows, so nobody has
 * to hand-write the WhatsApp Cloud API `template.components` JSON to fill in
 * a template's placeholders.
 *
 * Real end-to-end delivery against a live WhatsApp Business Account
 * credential and a real approved template has not been verified — no such
 * credential is available in this environment (see GW-36 in
 * HUF_INTEGRATIONS_GATEWAYS_TODO.md). "Send" here calls the same
 * `send_template` code path a WhatsApp agent tool call would use.
 */
export function WhatsAppTemplateComposer({ integrationSettings }: WhatsAppTemplateComposerProps) {
  const [open, setOpen] = useState(false);
  const [to, setTo] = useState('');
  const [templateName, setTemplateName] = useState('');
  const [languageCode, setLanguageCode] = useState('en_US');
  const [params, setParams] = useState<WhatsAppTemplateParam[]>([]);
  const [sending, setSending] = useState(false);

  const addParam = () => {
    setParams((prev) => [
      ...prev,
      { id: `param-${nextParamId++}`, component: 'body', index: prev.length + 1, value: '' },
    ]);
  };

  const removeParam = (id: string) => {
    setParams((prev) => prev.filter((p) => p.id !== id));
  };

  const updateParam = (id: string, patch: Partial<WhatsAppTemplateParam>) => {
    setParams((prev) => prev.map((p) => (p.id === id ? { ...p, ...patch } : p)));
  };

  const reset = () => {
    setTo('');
    setTemplateName('');
    setLanguageCode('en_US');
    setParams([]);
  };

  const handleSend = async () => {
    if (!to.trim() || !templateName.trim()) {
      toast.error('Recipient and template name are required');
      return;
    }
    setSending(true);
    try {
      const result = await sendWhatsAppTemplatePreview({
        to: to.trim(),
        templateName: templateName.trim(),
        languageCode: languageCode.trim() || 'en_US',
        params,
      });
      if (result.success) {
        toast.success('Template send request accepted by the WhatsApp API');
        setOpen(false);
        reset();
      } else {
        toast.error(result.error || 'WhatsApp rejected the template send');
      }
    } catch (error) {
      toast.error(getFrappeErrorMessage(error) || 'Failed to send WhatsApp template');
    } finally {
      setSending(false);
    }
  };

  const previewComponents = buildTemplateComponents(params);

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) reset();
      }}
    >
      <DialogTrigger asChild>
        <Button type="button" variant="outline" size="sm" className="gap-1.5 text-xs">
          <SendHorizontal className="h-3.5 w-3.5" />
          Send template
        </Button>
      </DialogTrigger>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Send a WhatsApp template</DialogTitle>
          <DialogDescription>
            Choose a template and fill in its placeholders below — no need to write the
            underlying API request by hand.
            {!integrationSettings && (
              <span className="mt-1 block text-amber-600">
                No credentials are connected to this gateway yet; connect one first.
              </span>
            )}
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-3">
          <label className="grid gap-1 text-xs font-medium text-ink">
            Recipient phone number
            <Input
              className="h-9 text-xs"
              placeholder="e.g. 15551234567"
              value={to}
              onChange={(e) => setTo(e.target.value)}
            />
          </label>

          <div className="grid grid-cols-2 gap-3">
            <label className="grid gap-1 text-xs font-medium text-ink">
              Template name
              <Input
                className="h-9 text-xs"
                placeholder="e.g. order_update"
                value={templateName}
                onChange={(e) => setTemplateName(e.target.value)}
              />
            </label>
            <label className="grid gap-1 text-xs font-medium text-ink">
              Language code
              <Input
                className="h-9 text-xs"
                placeholder="en_US"
                value={languageCode}
                onChange={(e) => setLanguageCode(e.target.value)}
              />
            </label>
          </div>

          <div className="grid gap-2 rounded-lg border border-line bg-paper p-3">
            <div className="flex items-center justify-between">
              <p className="text-xs font-semibold text-ink">Template parameters</p>
              <Button type="button" variant="ghost" size="sm" className="h-7 gap-1 text-[11px]" onClick={addParam}>
                <Plus className="h-3 w-3" />
                Add parameter
              </Button>
            </div>

            {params.length === 0 ? (
              <p className="text-[11px] text-steel">
                This template has no placeholders, or you haven't added any yet.
              </p>
            ) : (
              <div className="grid gap-2">
                {params.map((param) => (
                  <div key={param.id} className="grid grid-cols-[1fr_auto_1fr_auto] items-center gap-2">
                    <Select
                      value={param.component}
                      onValueChange={(v) => updateParam(param.id, { component: v as WhatsAppTemplateParam['component'] })}
                    >
                      <SelectTrigger className="h-8 text-[11px]">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="header">Header</SelectItem>
                        <SelectItem value="body">Body</SelectItem>
                        <SelectItem value="button">Button</SelectItem>
                      </SelectContent>
                    </Select>
                    <Input
                      type="number"
                      min={1}
                      className="h-8 w-14 text-[11px]"
                      value={param.index}
                      onChange={(e) => updateParam(param.id, { index: Number(e.target.value) || 1 })}
                    />
                    <Input
                      className="h-8 text-[11px]"
                      placeholder="Value"
                      value={param.value}
                      onChange={(e) => updateParam(param.id, { value: e.target.value })}
                    />
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      className="h-8 w-8 text-steel hover:text-destructive"
                      onClick={() => removeParam(param.id)}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {previewComponents.length > 0 && (
            <details className="rounded-lg border border-dashed border-line bg-paper p-3 text-[11px] text-steel">
              <summary className="cursor-pointer font-medium text-ink">Request preview</summary>
              <pre className="mt-2 overflow-x-auto whitespace-pre-wrap break-all">
                {JSON.stringify(previewComponents, null, 2)}
              </pre>
            </details>
          )}
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button type="button" onClick={handleSend} disabled={sending || !integrationSettings}>
            {sending ? 'Sending…' : 'Send template'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
