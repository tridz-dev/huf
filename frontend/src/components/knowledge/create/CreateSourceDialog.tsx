import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useForm, FormProvider } from 'react-hook-form';
import { zodFormResolver } from '@/lib/forms/zodFormResolver';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { Dialog, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import {
  DialogScrollBody,
  DialogScrollContent,
  DialogScrollFooter,
  DialogScrollHeader,
} from '@/components/ui/dialog-scroll';
import { Button } from '@/components/ui/button';
import { createKnowledgeSource } from '@/services/knowledgeApi';
import { knowledgeSourceNameExists } from '@/services/knowledge/libraryApi';
import { linkKnowledgeToAgent } from '@/services/agentApi';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import type { KnowledgeSourceDoc } from '@/types/knowledge.types';
import { knowledgeSourceFormSchema, type KnowledgeSourceFormValues } from '../types';
import { CreateSourceStepName, CreateSourceStepSearch } from './CreateSourceStepName';
import { CreateTestStep } from './CreateTestStep';
import { CreateAttachStep, type AttachMode } from './CreateAttachStep';
import { CreateStepper } from './CreateStepper';
import { AddContentDialog } from '../import/AddContentDialog';
import { CREATE_SOURCE_DEFAULTS, buildCreatePayload, embeddingProviderProblem, isSmartSearch } from './createSourceHelpers';
import { linkRoutes } from '@/lib/link-routes';

interface CreateSourceDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Agent to link the new source to (from /knowledge/new?agent=<id>). */
  agent?: string | null;
  /** Which choice the Add content step opens on. */
  initialAddTab?: 'upload' | 'storage';
}

export function CreateSourceDialog({ open, onOpenChange, agent, initialAddTab }: CreateSourceDialogProps) {
  const navigate = useNavigate();
  const [created, setCreated] = useState<KnowledgeSourceDoc | null>(null);
  const [busy, setBusy] = useState(false);
  const [linked, setLinked] = useState<unknown>(null);
  const [phase, setPhase] = useState<'name' | 'search' | 'content' | 'test' | 'attach'>('name');
  const [tested, setTested] = useState(false);
  const [attachAgent, setAttachAgent] = useState(agent ?? '');
  const [attachMode, setAttachMode] = useState<AttachMode>('Optional');

  const form = useForm<KnowledgeSourceFormValues>({
    resolver: zodFormResolver(knowledgeSourceFormSchema),
    defaultValues: CREATE_SOURCE_DEFAULTS,
    mode: 'onChange',
  });

  useEffect(() => {
    if (open) {
      form.reset(CREATE_SOURCE_DEFAULTS);
      setCreated(null);
      setLinked(null);
      setPhase('name');
      advancing.current = false;
      setTested(false);
      setAttachAgent(agent ?? '');
      setAttachMode('Optional');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, form]);

  const values = form.watch();
  const firstError = Object.values(form.formState.errors).find((e) => e?.message)?.message as string | undefined;
  let blockReason: string | null = null;
  if (!values.source_name?.trim()) blockReason = 'Enter a name to continue';
  else if (firstError) blockReason = firstError;
  else if (isSmartSearch(values.knowledge_type) && !values.embedding_model?.trim())
    blockReason = 'Choose a model for smart search';
  else blockReason = embeddingProviderProblem(values.knowledge_type, values.embedding_model ?? '', values.embedding_provider);

  const edited = (['chunk_size', 'chunk_overlap'] as const).filter((k) => values[k] !== CREATE_SOURCE_DEFAULTS[k]).length;
  const footNote = blockReason ?? (edited > 0 ? `${edited} ${edited === 1 ? 'change' : 'changes'} in advanced options` : null);

  const advancing = useRef(false);
  const finish = () => {
    // The content step reports "done" through several callbacks; only the first advances.
    if (!created || advancing.current) return;
    advancing.current = true;
    setPhase('test');
  };
  const finishWith = (to: string | null) => {
    if (!created) return;
    onOpenChange(false);
    if (to) {
      navigate(`${linkRoutes.agent(to)}#knowledge`, { state: { linkedKnowledge: linked, showTab: 'knowledge' }, replace: true });
    } else {
      navigate(`/knowledge/${encodeURIComponent(created.name)}`);
    }
  };

  const attach = async () => {
    if (!created) return;
    if (attachAgent) {
      setBusy(true);
      try {
        setLinked(await linkKnowledgeToAgent(attachAgent, created.name, { mode: attachMode }));
        toast.success('Knowledge source created and attached to the agent');
      } catch (e) {
        toast.error(getFrappeErrorMessage(e) || 'Created, but could not attach it to the agent');
      } finally {
        setBusy(false);
      }
    }
    finishWith(attachAgent || null);
  };

  const submitting = useRef(false);
  const submit = form.handleSubmit(async (v) => {
    if (submitting.current) return; // double-click / Enter guard
    submitting.current = true;
    setBusy(true);
    try {
      try {
        if (await knowledgeSourceNameExists(v.source_name)) {
          form.setError('source_name', { message: 'A source with this name already exists. Choose another name.' });
          setPhase('name');
          return;
        }
      } catch {
        // Lookup failed: let the server's uniqueness check decide.
      }
      const doc = await createKnowledgeSource(buildCreatePayload(v));
      toast.success('Knowledge source created');
      setCreated(doc);
      setPhase('content');
    } catch (e) {
      toast.error(getFrappeErrorMessage(e) || 'Could not create this knowledge source');
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  });

  if (created && phase === 'content') {
    return (
      <AddContentDialog
        open={open}
        onOpenChange={(o) => {
          // A finished step may report its close before its done-callback: wait a tick to tell them apart.
          if (!o) setTimeout(() => !advancing.current && finishWith(null), 0);
        }}
        knowledgeSource={created.name}
        sourceLabel={created.source_name || created.name}
        onStarted={finish}
        onInputAdded={finish}
        onSkip={finish}
        initialTab={initialAddTab}
        headerExtra={<CreateStepper step={3} />}
      />
    );
  }

  const stepNo = phase === 'name' ? 1 : phase === 'search' ? 2 : phase === 'test' ? 4 : 5;
  const nameBlock = !values.source_name?.trim() ? 'Enter a name to continue' : form.formState.errors.source_name?.message ?? null;
  const searchBlock = blockReason;

  return (
    <Dialog open={open} onOpenChange={(o) => (busy ? undefined : o ? onOpenChange(o) : created ? finishWith(null) : onOpenChange(false))}>
      <DialogScrollContent className="max-w-[720px]">
        <DialogScrollHeader>
          <DialogTitle>New knowledge source</DialogTitle>
          <DialogDescription asChild>
            <div>
              <CreateStepper step={stepNo as 1 | 2 | 4 | 5} />
            </div>
          </DialogDescription>
        </DialogScrollHeader>
        <FormProvider {...form}>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (phase === 'name') {
                if (!nameBlock) setPhase('search');
              } else if (phase === 'search') {
                void submit(e);
              } else if (phase === 'test') {
                setPhase('attach');
              } else {
                void attach();
              }
            }}
            className="contents"
          >
            <DialogScrollBody className="py-2">
              {phase === 'name' && <CreateSourceStepName />}
              {phase === 'search' && <CreateSourceStepSearch />}
              {phase === 'test' && created && <CreateTestStep source={created} onResult={setTested} />}
              {phase === 'attach' && <CreateAttachStep agent={attachAgent} onAgent={setAttachAgent} mode={attachMode} onMode={setAttachMode} lockedAgent={!!agent} />}
            </DialogScrollBody>
            <DialogScrollFooter>
              {phase === 'name' && nameBlock && <span className="mr-auto self-center text-sm text-steel">{nameBlock}</span>}
              {phase === 'search' && footNote && <span className="mr-auto self-center text-sm text-steel">{footNote}</span>}
              {phase === 'test' && <span className="mr-auto self-center text-sm text-steel">{tested ? 'Looks good? Continue to attach it.' : 'You can skip the test and come back later.'}</span>}
              {(phase === 'name' || phase === 'search') && (
                <Button type="button" variant="outline" onClick={() => (phase === 'name' ? onOpenChange(false) : setPhase('name'))} disabled={busy}>
                  {phase === 'name' ? 'Cancel' : 'Back'}
                </Button>
              )}
              {phase === 'test' && !tested && (
                <Button type="button" variant="outline" onClick={() => setPhase('attach')}>
                  Skip test
                </Button>
              )}
              {phase === 'attach' && (
                <Button type="button" variant="outline" onClick={() => setPhase('test')} disabled={busy}>
                  Back
                </Button>
              )}
              <Button type="submit" disabled={busy || (phase === 'name' && !!nameBlock) || (phase === 'search' && !!searchBlock)}>
                {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                {phase === 'name' ? 'Continue' : phase === 'search' ? 'Create and add content' : phase === 'test' ? 'Continue to attach' : attachAgent ? 'Attach and finish' : 'Finish without attaching'}
              </Button>
            </DialogScrollFooter>
          </form>
        </FormProvider>
      </DialogScrollContent>
    </Dialog>
  );
}
