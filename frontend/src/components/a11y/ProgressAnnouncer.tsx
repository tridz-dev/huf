import { useEffect, useRef, useState } from 'react';
import { LiveRegion } from './LiveRegion';

interface ProgressAnnouncerProps {
  /** Plain-words label, e.g. "Importing pages". */
  label: string;
  /** 0..100, or undefined when the amount is unknown. */
  percent?: number;
  /** Terminal text such as "Import finished"; replaces the progress line when set. */
  doneText?: string;
  /** Minimum percent step between announcements, so a ticking bar does not chatter. */
  step?: number;
}

/** Throttled progress announcements for screen readers. Renders no visible UI. */
export function ProgressAnnouncer({ label, percent, doneText, step = 10 }: ProgressAnnouncerProps) {
  const last = useRef<number | null>(null);
  const [text, setText] = useState('');
  useEffect(() => {
    if (doneText) {
      setText(doneText);
      // A finished run must not leak its last bucket into the next one.
      last.current = null;
      return;
    }
    if (percent === undefined) {
      if (last.current === null) setText(`${label}…`);
      last.current = -1;
      return;
    }
    const bucket = Math.floor(percent / step) * step;
    if (last.current !== bucket) {
      last.current = bucket;
      setText(`${label}: ${bucket}%`);
    }
  }, [label, percent, doneText, step]);
  return <LiveRegion data-testid="progress-announcer">{text}</LiveRegion>;
}
