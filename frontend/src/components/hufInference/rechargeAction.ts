import { getHufRechargeLink } from '@/services/hufInferenceApi';

/** Opens the secure HUF Inference checkout for the amount in a new tab. Throws if the link cannot be made. */
export async function openRecharge(usd: number): Promise<void> {
  const { url } = await getHufRechargeLink(usd);
  window.open(url, '_blank', 'noopener,noreferrer');
}
