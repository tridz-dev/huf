import { useEffect, useState } from 'react';
import { db } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import { getAgent } from '@/services/agentApi';
import { capabilitiesFrom, type UploadCapabilities } from './guards/attachments';

const cache = new Map<string, UploadCapabilities>();

/**
 * What the agent's model can read, for the picker `accept` list and early
 * rejection. Null until known (or when the lookup fails): callers then keep
 * the full list and the server stays the authority.
 */
export function useUploadCapabilities(agentName: string, model: string | null | undefined, enabled: boolean): UploadCapabilities | null {
  const key = `${agentName}::${model ?? ''}`;
  const [caps, setCaps] = useState<UploadCapabilities | null>(cache.get(key) ?? null);

  useEffect(() => {
    if (!enabled || !agentName || !model) {
      setCaps(null);
      return;
    }
    const hit = cache.get(key);
    if (hit) {
      setCaps(hit);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const [agent, modelDoc] = await Promise.all([
          getAgent(agentName),
          db.getDoc(doctype['AI Model'], model) as Promise<{ modalities?: string }>,
        ]);
        const next = capabilitiesFrom(modelDoc?.modalities, agent);
        cache.set(key, next);
        if (!cancelled) setCaps(next);
      } catch {
        if (!cancelled) setCaps(null);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [key, agentName, model, enabled]);

  return caps;
}
