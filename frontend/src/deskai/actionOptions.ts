/** Capabilities an administrator can allow. A kind missing here cannot be switched on from the settings page. */
export type ActionGroup = 'read' | 'draft' | 'publish';

export const ACTION_OPTIONS: Array<{
  value: string;
  label: string;
  group: ActionGroup;
  description?: string;
}> = [
  { value: 'navigate', label: 'Open Desk routes', group: 'read' },
  { value: 'record_read', label: 'Read records', group: 'read' },
  { value: 'list_read', label: 'Read lists', group: 'read' },
  { value: 'report_read', label: 'Read reports', group: 'read' },
  {
    value: 'studio_draft_text',
    label: 'Edit Studio draft text',
    group: 'draft',
    description: 'Propose changes to draft pages only. Nothing goes live.',
  },
  {
    value: 'studio_draft_patch',
    label: 'Edit Studio draft layout',
    group: 'draft',
    description:
      'Propose small changes to blocks, styles and filters on draft pages only. Nothing goes live.',
  },
  {
    value: 'builder_page_draft_create',
    label: 'Create website page draft',
    group: 'draft',
    description:
      'Propose an unpublished page in Frappe Builder. Needs Builder, and a user who may create Builder pages.',
  },
  {
    value: 'builder_draft_patch',
    label: 'Edit website page draft',
    group: 'draft',
    description:
      'Propose small changes to a Builder page draft. A live page stays as it is until it is published.',
  },
  {
    value: 'studio_publish_page',
    label: 'Publish Studio page',
    group: 'publish',
    description:
      'Make a draft page live after a separate confirmation. Allow this separately from draft editing.',
  },
  {
    value: 'studio_restore_page',
    label: 'Restore previous Studio revision',
    group: 'publish',
    description:
      'Republish the revision that was live before a publish that could not be verified. Allow this separately from publishing.',
  },
  {
    value: 'builder_publish_page',
    label: 'Publish website page',
    group: 'publish',
    description:
      'Make a Builder page live after a review that shows who can see it and which records it makes public.',
  },
  {
    value: 'desk_page_register',
    label: 'Register Desk page',
    group: 'publish',
    description:
      'Expose an installed Frappe UI island as a Desk page. Needs developer mode and the Administrator account.',
  },
  {
    value: 'web_page_create',
    label: 'Create Web Page from a template',
    group: 'publish',
    description:
      'Fill a Web Template with plain text values. You choose published or unpublished in the review.',
  },
  {
    value: 'report_builder_save',
    label: 'Save Report Builder report',
    group: 'publish',
    description:
      'Save fields, filters and order for a Report Builder report. Query and script reports are never changed.',
  },
  {
    value: 'studio_app_draft_create',
    label: 'Create a Studio draft',
    group: 'publish',
    description: 'Allow the Administrator to review and create unpublished Studio pages.',
  },
  {
    value: 'app_blueprint_create',
    label: 'Create a Desk app',
    group: 'publish',
    description:
      'Let the Administrator review and create custom forms, list views, reports and a workspace together.',
  },
];
