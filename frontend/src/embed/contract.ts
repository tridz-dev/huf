/**
 * Version of the embed contract (docs/flow/BUILDER_EMBED.md): `major.minor`. The minor grows when the contract gains
 * something a host may rely on (a message field, a theme token); the major changes when a host must change.
 * The frame sends it in `guest.ready`; `<huf-flow-builder>` exposes it as `HufFlowBuilder.contract`.
 */
export const EMBED_CONTRACT = '1.2';

const VERSION = /^(\d{1,3})\.(\d{1,3})$/;

/** [major, minor] of a `major.minor` string, or null. */
export function parseContract(value: unknown): [number, number] | null {
  if (typeof value !== 'string') return null;
  const match = VERSION.exec(value);
  return match ? [Number(match[1]), Number(match[2])] : null;
}

/** A frame serves a host written for `wanted` when the majors match and the frame's minor is not older. */
export function contractSatisfies(offered: string, wanted: string): boolean {
  const have = parseContract(offered);
  const need = parseContract(wanted);
  return Boolean(have && need && have[0] === need[0] && have[1] >= need[1]);
}
