// Evidence harness only: stands in for the persisted-artifact API so each canvas state can be drawn.
const target = { doctype: 'Studio Page', docname: 'claim-queue', revision: '2026-12-07 09:12:44' };
const base = { version: 1, id: 'art-1', conversation: 'conv-1', target };
const payloads: Record<string, unknown> = {
  draft: {
    ...base, kind: 'draft_diff', state: 'pending', title: 'Claim queue draft',
    changes: [
      { label: 'Page heading', before: 'Warranty claims', after: 'Claim queue' },
      { label: 'Intro text', before: null, after: 'Open claims, oldest first, with owner and age.' },
    ],
  },
  record: {
    ...base, kind: 'record', title: 'Warranty Claim WC-0008',
    target: { doctype: 'Warranty Claim', docname: 'WC-0008', revision: '2026-12-07 08:01:10' },
    fields: [
      { label: 'Status', value: 'Open' }, { label: 'Customer', value: 'Northwind Traders' },
      { label: 'Amount', value: 1240.5 }, { label: 'Escalated', value: false }, { label: 'Resolved on', value: null },
    ],
  },
  report: {
    ...base, kind: 'report_result', title: 'Open claims',
    target: { doctype: 'Report', docname: 'Open claims', revision: '2026-12-06 17:20:03' },
    columns: ['Claim', 'Customer', 'Status', 'Age (days)'],
    rows: [['WC-0008', 'Northwind Traders', 'Open', 3], ['WC-0011', 'Contoso Ltd', 'Open', 8], ['WC-0014', 'Fabrikam', 'Waiting', 12]],
    truncated: false,
  },
  preview: { ...base, kind: 'studio_preview', title: 'Claim queue', url: '/dev/claims/queue' },
  stale: {
    ...base, kind: 'draft_diff', state: 'stale', title: 'Claim queue draft',
    changes: [{ label: 'Page heading', before: 'Warranty claims', after: 'Claim queue' }],
  },
  empty: {
    ...base, kind: 'report_result', title: 'Open claims',
    target: { doctype: 'Report', docname: 'Open claims', revision: '2026-12-06 17:20:03' },
    columns: ['Claim'], rows: [],
  },
  failure: { version: 1, id: 'err-1', conversation: 'conv-1', kind: 'error', code: 'publish_failed', message: 'The page could not be published. Your reviewed draft is unchanged.', retryable: true },
  policy: { version: 1, id: 'err-2', conversation: 'conv-1', kind: 'error', code: 'developer_mode_off', message: 'Desk pages can only be registered while developer mode is on for this site.' },
};

export async function getArtifact(name: string) {
  if (name === 'loading') return new Promise<never>(() => {});
  if (name === 'load-error') throw new Error('The canvas could not be loaded. Check your connection and try again.');
  if (name === 'denied') throw new Error('Insufficient Permission for Artifact');
  const payload = payloads[name];
  return { name, artifact_type: 'text', title: name, content: JSON.stringify(payload), conversation: 'conv-1' };
}
export const getArtifactHtml = async () => '';
export const previewDocumentHtml = async () => '';
export const exportArtifact = async () => null;
export type ArtifactDoc = { name: string; artifact_type: string; content: string; conversation: string; title?: string };
