/** Must match DEFAULT_MAX_TURNS in huf/ai/run_budget.py. */
export const DEFAULT_MAX_TURNS_CEILING = 20;

/** Help text for the Max turns field; says what the server will really run. */
export function maxTurnsHint(value: number | null | undefined, ceiling: number): string {
  if (value && value > ceiling) {
    return `Agent Settings caps runs at ${ceiling} turns, so this agent will stop after ${ceiling}. Raise "Max turns ceiling" in Agent Settings to allow more.`;
  }
  return `Consecutive actions in a single run. Capped at ${ceiling} by Agent Settings (Max turns ceiling).`;
}

