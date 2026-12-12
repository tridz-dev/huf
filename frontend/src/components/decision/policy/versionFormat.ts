import { formatTimeAgo } from '@/utils/time';
import { formatAbsoluteTime } from '@/lib/serverTime';

/** One spelling for a version everywhere: "v1". */
export function formatVersion(versionNumber: number | null | undefined): string {
  return versionNumber === null || versionNumber === undefined ? '–' : `v${versionNumber}`;
}

/** Localized relative time for lists ("5 hours ago"); `title` carries the exact local time. */
export function relativeTime(value: string | null | undefined): { text: string; title: string } {
  return { text: value ? formatTimeAgo(value) : '–', title: value ? formatAbsoluteTime(value) : '' };
}
