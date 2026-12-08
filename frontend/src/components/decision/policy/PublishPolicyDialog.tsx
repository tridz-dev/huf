import { Checkbox } from '@/components/ui/checkbox';
import { Label } from '@/components/ui/label';
import { ConfirmActionDialog } from './ConfirmActionDialog';
import { formatVersion } from './versionFormat';

interface PublishPolicyDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  policyTitle: string;
  publishedVersion: number | null;
  enabled: boolean;
  enableOnPublish: boolean;
  onEnableOnPublishChange: (value: boolean) => void;
  onConfirm: () => void;
}

/** Confirms a publish, and offers to enable a disabled policy in the same step. */
export function PublishPolicyDialog({
  open,
  onOpenChange,
  policyTitle,
  publishedVersion,
  enabled,
  enableOnPublish,
  onEnableOnPublishChange,
  onConfirm,
}: PublishPolicyDialogProps) {
  return (
    <ConfirmActionDialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Publish ${policyTitle}?`}
      description={
        publishedVersion !== null
          ? `The saved draft becomes a new version. ${formatVersion(publishedVersion)} is retired and stops serving new calls; runs already pinned to it keep using it.`
          : 'The saved draft becomes the first published version and starts serving calls.'
      }
      confirmLabel="Publish"
      onConfirm={onConfirm}
    >
      {!enabled && (
        <div className="flex items-center gap-2 py-2">
          <Checkbox
            id="enable-on-publish"
            checked={enableOnPublish}
            onCheckedChange={(checked) => onEnableOnPublishChange(checked === true)}
          />
          <Label htmlFor="enable-on-publish" className="text-sm text-ink">
            Also enable this policy (it is disabled and would be skipped)
          </Label>
        </div>
      )}
    </ConfirmActionDialog>
  );
}
