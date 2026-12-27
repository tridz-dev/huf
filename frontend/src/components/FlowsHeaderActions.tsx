import { useEffect, useState } from 'react';
import { Play, History, Upload, Loader2, Save, CheckCircle2, Circle, Settings, CircleOff, Users, GitCompare } from 'lucide-react';
import { useLocation, useNavigate } from 'react-router-dom';
import { Button } from './ui/button';
import { useFlowContext } from '../contexts/FlowContext';
import { FlowRunHistory } from './FlowRunHistory';
import { FlowVersionHistoryDrawer } from './flow/versions/FlowVersionHistoryDrawer';
import { FlowMembersPanel } from './flow/members/FlowMembersPanel';
import { FlowRunViewer } from './FlowRunViewer';
import { FlowSettingsModal } from './modals/FlowSettingsModal';
import { ConvertToProcedureDialog } from './ConvertToProcedureDialog';
import { FlowChecklist } from './flow/frame/FlowChecklist';
import { finishText } from './flow/frame/frameIssues';
import { useFlowIssues } from '@/hooks/flow/useFlowIssues';
import { useFrozenWhilePressed } from '@/hooks/flow/useFrozenWhilePressed';
import { RunFlowDialog } from './flow/RunFlowDialog';
import { PublishFlowDialog } from './flow/publish/PublishFlowDialog';
import { UnpublishFlowDialog } from './flow/publish/UnpublishFlowDialog';
import { FlowHelpPopover } from './flow/FlowHelpPopover';
import { DisabledReason } from './flow/DisabledReason';
import { HeaderOverflowMenu } from './flow/header/HeaderOverflowMenu';
import { useFlowHeaderActions } from './flow/header/useFlowHeaderActions';
import { showSaveStatus } from './flow/header/saveStatus';
import { useFlowPermissions } from '@/hooks/flow/useFlowPermissions';
import { publishBlockedReason } from '@/lib/flow/flowPublishGuard';
import { codePublishBlockedReason } from '@/lib/flow-graph/codeFlow';
import { useCodeFlowStatus } from '@/lib/flow-graph/useCodeFlowStatus';
import { useConvertedProcedure } from './flow/canvas/useCanvasEffects';
import { usePhoneFlowView } from './flow/phone/usePhoneFlowView';
import { UndoRedoButtons } from './flow/header/UndoRedoButtons';
import { useFlowCommand } from './flow/shortcuts/flowCommands';
import { withShortcut } from './flow/shortcuts/shortcutHints';
import { toast } from '@/lib/toast';
import { useRunParam } from '@/hooks/flow/useRunParam';
import { useStepParam } from '@/hooks/flow/useStepParam';
import { flowStatusKind, StatusPill } from './common/StatusPill';
import { HIT_TARGET, useViewport } from '@/lib/ui/responsive';
import { cn } from '@/lib/utils';
import { RUN_BUTTON_LABEL } from '@/lib/flow-run/flowRunPayload';

/** The Help button fits from this width up; below it Help & shortcuts lives in the "..." menu. */
const HELP_BUTTON_FROM = 1360;

export { FlowToolbarTitle } from './flow/header/FlowToolbarTitle';

/**
 * The editor's header buttons. Above 1200px everything is on show; at 1200px and narrower Help, Run history, Flow settings,
 * Tidy layout, Convert to procedure and the status move into a "..." menu, leaving the save state, Save, a labelled Run and a
 * labelled Publish. On a phone the editing buttons go and Run (or "Run test" on a draft), Publish and "..." remain.
 */
export function FlowsHeaderActions() {
  const { activeFlow, saveState, hasUnsavedChanges, tidyLayout } = useFlowContext();
  const { canManage, canPublishSensitive, canPublishChat, canPublishRecords, readOnlyReason } = useFlowPermissions();
  const { isCompact, isPhone, width } = useViewport();
  const header = useFlowHeaderActions();
  const isPublished = activeFlow?.status === 'active';
  // A Data trigger or a web request step needs an extra permission to publish; say why Publish is off.
  const { status: codeStatus } = useCodeFlowStatus();
  const publishBlocked =
    publishBlockedReason(activeFlow?.nodes ?? [], canPublishSensitive, canPublishChat, canPublishRecords) ??
    codePublishBlockedReason(activeFlow?.nodes ?? [], codeStatus);
  const [showHistory, setShowHistory] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [showMembers, setShowMembers] = useState(false);
  const [showVersions, setShowVersions] = useState(false);
  const [showConvert, setShowConvert] = useState(false);
  const [selectedRunId, setSelectedRunId] = useRunParam();
  useStepParam();
  const phoneView = usePhoneFlowView();
  const convertedProcedure = useConvertedProcedure(isCompact && !isPhone ? activeFlow?.id : undefined, activeFlow?.version, saveState);

  const location = useLocation();
  const navigate = useNavigate();

  useEffect(() => {
    if (new URLSearchParams(location.search).get('settings') === '1') setShowSettings(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.search]);

  const handleCloseSettings = () => {
    setShowSettings(false);
    if (new URLSearchParams(location.search).has('settings')) {
      navigate({ pathname: location.pathname, search: '' }, { replace: true });
    }
  };

  // The keyboard shortcuts and the Cmd+K palette ask the header to do these (see flow/shortcuts/flowCommands).
  const editorKeys = canManage && !isPhone;
  useFlowCommand('save', () => (hasUnsavedChanges ? void header.handleSaveDraft() : toast('Everything is saved', { id: 'flow-save-toast', duration: 2000 })), editorKeys);
  useFlowCommand('run', () => void header.handleRun(), editorKeys);
  useFlowCommand('publish', () => {
    if (isPublished) toast.info('This flow is already live');
    else if (publishBlocked) toast.info('Publishing is off', { description: publishBlocked });
    else void header.handlePublish();
  }, editorKeys);
  useFlowCommand('settings', () => setShowSettings(true), !isPhone);
  useFlowCommand('runs', () => setShowHistory(true), !isPhone);

  const issues = useFlowIssues();
  // The status word changes with the count: hold it while a button is pressed (see useFrozenWhilePressed).
  const statusKind = flowStatusKind(activeFlow?.status, useFrozenWhilePressed(issues.length));
  const hit = cn('gap-2', HIT_TARGET);
  const showSaveState = showSaveStatus({ hasFlow: !!activeFlow, isPhone, canManage });

  const publishButton = isPublished ? (
    <Button
      variant="outline"
      size="sm"
      className={hit}
      data-testid="flow-unpublish"
      title="Unpublish: turn the triggers off. The flow becomes a draft again"
      onClick={() => header.setShowUnpublish(true)}
      disabled={!activeFlow || header.isUnpublishing || !canManage}
    >
      <CircleOff className="w-4 h-4" />
      Unpublish
    </Button>
  ) : (
    <Button
      variant={isPhone ? 'outline' : 'display'}
      size="sm"
      className={hit}
      data-testid="flow-publish"
      title="Publish: turn the trigger on so the flow starts by itself (webhook calls, schedule or record changes)"
      onClick={header.handlePublish}
      disabled={!activeFlow || header.isPublishing || !canManage || !!publishBlocked}
    >
      {header.isPublishing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
      Publish
    </Button>
  );

  return (
    <div className="flex items-center gap-2 max-[1499px]:gap-1">
      {/* Save state (bare dot + text, no chip background). Nothing is edited on a phone, so it has none. */}
      {showSaveState && (
        <div className="mr-1 flex items-center gap-1.5 text-muted-foreground" data-testid="flow-save-state">
          {saveState === 'saving' ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : saveState === 'error' ? (
            <Circle className="w-3.5 h-3.5 text-destructive" />
          ) : hasUnsavedChanges ? (
            <Circle className="w-3.5 h-3.5 text-signal fill-signal" />
          ) : (
            <CheckCircle2 className="w-3.5 h-3.5 text-good" />
          )}
          <span className="text-xs font-medium">
            {saveState === 'saving' ? 'Saving...' : saveState === 'error' ? 'Save Failed' : hasUnsavedChanges ? 'Unsaved' : 'Saved'}
          </span>
          {canManage && <FlowChecklist live={isPublished} />}
        </div>
      )}

      {isPhone && canManage && <FlowChecklist live={isPublished} separator={false} menuOnly className="absolute" />}

      {canManage && !isPhone && !isCompact && <UndoRedoButtons />}

      {!isCompact && <FlowHelpPopover />}

      {/* Save Draft Button: a label from 1200px up, an icon (with its name for screen readers) when narrow */}
      {!isPhone && (
        <DisabledReason reason={canManage ? null : readOnlyReason}>
          <Button
            variant="outline"
            size="sm"
            className={hit}
            data-testid="flow-save"
            aria-label="Save"
            title={withShortcut('Save your changes', 'flow-save')}
            onClick={header.handleSaveDraft}
            disabled={!activeFlow || saveState === 'saving' || !hasUnsavedChanges}
          >
            <Save className="w-4 h-4" />
            {!isCompact && 'Save'}
          </Button>
        </DisabledReason>
      )}

      {!isCompact && (
        <>
          <Button variant="outline" size="sm" className={hit} data-testid="flow-runs" aria-label="Runs" title="Runs: see every run of this flow and what each step did" onClick={() => setShowHistory(true)} disabled={!activeFlow}>
            <History className="w-4 h-4" />
            <span className="hidden min-[1440px]:inline">Runs</span>
          </Button>
          <Button variant="outline" size="sm" className={hit} data-testid="flow-versions-open" aria-label="Versions" title="Versions: every publish, compare and roll back" onClick={() => setShowVersions(true)} disabled={!activeFlow}>
            <GitCompare className="w-4 h-4" />
            <span className="hidden min-[1440px]:inline">Versions</span>
          </Button>
          <Button variant="outline" size="sm" className={hit} data-testid="flow-members-open" aria-label="People" title="People: who has gone through this flow" onClick={() => setShowMembers(true)} disabled={!activeFlow}>
            <Users className="w-4 h-4" />
            <span className="hidden min-[1440px]:inline">People</span>
          </Button>
          <Button
            variant="outline"
            size="sm"
            className={hit}
            data-testid="flow-settings"
            aria-label="Settings"
            title={canManage ? 'Settings: name, description and category' : 'Settings: see the name, description and category'}
            onClick={() => setShowSettings(true)}
            disabled={!activeFlow}
          >
            <Settings className="w-4 h-4" />
            <span className="hidden min-[1440px]:inline">Settings</span>
          </Button>
        </>
      )}

      {/* Run: always labelled. A draft's run is a test: nothing is turned on. */}
      <DisabledReason reason={canManage ? null : readOnlyReason}>
        <Button
          variant={isPhone ? 'default' : 'outline'}
          size="sm"
          className={hit}
          data-testid="flow-run"
          aria-label={RUN_BUTTON_LABEL}
          title={withShortcut('Run a test: starts the flow once with the input you choose. Nothing is sent unless you choose Run for real', 'flow-run')}
          onClick={header.handleRun}
          disabled={!activeFlow || !canManage}
        >
          <Play className="w-4 h-4" />
          {RUN_BUTTON_LABEL}
        </Button>
      </DisabledReason>

      {/* Publish / Unpublish: always labelled */}
      {activeFlow && !isCompact && (
        <span data-testid={isPublished ? 'flow-published-badge' : 'flow-draft-badge'} className="inline-flex">
          <StatusPill kind={statusKind} data-testid="flow-status-pill" title={isPublished ? 'Live: the trigger is on' : 'Draft: the trigger is off until you publish'} />
        </span>
      )}
      <DisabledReason reason={!canManage ? readOnlyReason : isPublished ? null : publishBlocked}>{publishButton}</DisabledReason>

      {!isCompact && width < HELP_BUTTON_FROM && (
        <HeaderOverflowMenu
          helpOnly
          statusKind={statusKind}
          canManage={canManage}
          readOnlyReason={readOnlyReason}
          hasSteps={false}
          convertedProcedure={null}
          onOpenRuns={() => undefined}
          onOpenSettings={() => undefined}
          onTidy={() => undefined}
          onConvert={() => undefined}
          editTools
        />
      )}

      {isCompact && (
        <HeaderOverflowMenu
          statusKind={statusKind}
          canManage={canManage}
          readOnlyReason={readOnlyReason}
          hasSteps={(activeFlow?.nodes.length ?? 0) > 1}
          convertedProcedure={convertedProcedure}
          onOpenRuns={() => setShowHistory(true)}
          onOpenMembers={() => setShowMembers(true)}
          onOpenSettings={() => setShowSettings(true)}
          onTidy={tidyLayout}
          onConvert={() => setShowConvert(true)}
          editTools={!isPhone}
          checklistText={isPhone && canManage ? finishText(issues) : ''}
          extra={isPhone ? phoneView.menuItem : undefined}
        />
      )}

      {activeFlow && (
        <PublishFlowDialog
          open={header.showPublish}
          onOpenChange={header.setShowPublish}
          flowId={activeFlow.id}
          flowName={activeFlow.name}
          trigger={activeFlow.nodes.find((n) => n.data.nodeType === 'trigger')?.data.triggerConfig}
          steps={activeFlow.nodes}
          problems={issues.map((i) => ({ title: i.nodeLabel, message: i.message }))}
          publishing={header.isPublishing}
          onConfirm={(note) => void header.confirmPublish(note)}
        />
      )}
      <UnpublishFlowDialog
        open={header.showUnpublish}
        onOpenChange={header.setShowUnpublish}
        flowName={activeFlow?.name ?? ''}
        trigger={activeFlow?.nodes.find((n) => n.data.nodeType === 'trigger')?.data.triggerConfig}
        busy={header.isUnpublishing}
        onConfirm={() => void header.handleUnpublish()}
      />

      {activeFlow && (
        <FlowVersionHistoryDrawer
          flowId={activeFlow.id}
          open={showVersions}
          onOpenChange={setShowVersions}
          canManage={canManage}
          onApplied={() => window.location.reload()}
          stepName={(id) => activeFlow.nodes.find((n) => n.id === id)?.data.label}
        />
      )}
      {activeFlow && (
        <FlowMembersPanel flowId={activeFlow.id} open={showMembers} onOpenChange={setShowMembers} stepName={(id) => activeFlow.nodes.find((n) => n.id === id)?.data.label} />
      )}
      {activeFlow && (
        <FlowRunHistory flowId={activeFlow.id} open={showHistory} onOpenChange={setShowHistory} onSelectRun={setSelectedRunId} onRunTest={() => { setShowHistory(false); void header.handleRun(); }} />
      )}
      <FlowRunViewer
        runId={selectedRunId}
        onClose={() => setSelectedRunId(null)}
        onBack={activeFlow ? () => { setSelectedRunId(null); setShowHistory(true); } : undefined}
      />
      <RunFlowDialog
        open={header.showRunDialog}
        flowId={activeFlow?.id ?? null}
        flowName={activeFlow?.name}
        onOpenChange={header.setShowRunDialog}
        onRun={header.startRun}
      />
      <FlowSettingsModal open={showSettings} onClose={handleCloseSettings} />
      {activeFlow && isCompact && !isPhone && (
        <ConvertToProcedureDialog flowId={activeFlow.id} flowName={activeFlow.name} open={showConvert} onOpenChange={setShowConvert} />
      )}
    </div>
  );
}
