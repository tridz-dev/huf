import type { ReactNode } from 'react';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';

export type ErrorNext = { step: number | null; linkText: string; failedCheck: number };

/** Where each error code sends the user (step index, null = stay) and which checklist line failed. */
const ERROR_NEXT: Record<string, ErrorNext> = {
  unreachable: { step: 0, linkText: 'Change the site address', failedCheck: 0 },
  dns_error: { step: 0, linkText: 'Change the site address', failedCheck: 0 },
  ssrf_blocked: { step: 0, linkText: 'Change the site address', failedCheck: 0 },
  not_frappe: { step: 0, linkText: 'Change the site address', failedCheck: 0 },
  tls_error: { step: 0, linkText: 'Change the site address', failedCheck: 0 },
  timeout: { step: null, linkText: '', failedCheck: 0 },
  no_mcp_access: { step: 1, linkText: 'Back to step 2: prepare your site', failedCheck: 1 },
  mcp_disabled: { step: 1, linkText: 'Back to step 2: prepare your site', failedCheck: 1 },
  mcp_failed: { step: 1, linkText: 'Back to step 2: prepare your site', failedCheck: 1 },
  bad_key: { step: null, linkText: '', failedCheck: 2 },
  whoami_failed: { step: null, linkText: '', failedCheck: 2 },
  roles_failed: { step: 1, linkText: 'Back to step 2: prepare your site', failedCheck: 3 },
  builder: { step: 1, linkText: 'Create a limited user', failedCheck: 3 },
  builder_blocked: { step: 1, linkText: 'Create a limited user', failedCheck: 3 },
  unknown_adapter: { step: null, linkText: '', failedCheck: 3 },
  not_tested: { step: null, linkText: '', failedCheck: 3 },
  revoked: { step: null, linkText: '', failedCheck: 2 },
  label_exists: { step: null, linkText: '', failedCheck: 2 },
};
const DEFAULT_NEXT: ErrorNext = { step: null, linkText: '', failedCheck: 3 };
export const errorNext = (code: string): ErrorNext => ERROR_NEXT[code] ?? DEFAULT_NEXT;

/** Every code the backend can send (huf/api/remote_sites.py FRIENDLY_MESSAGES plus unknown_adapter) must have a place here. */
export const HANDLED_ERROR_CODES = Object.keys(ERROR_NEXT);

const KEY_PROBLEM_CODES = ['bad_key', 'no_mcp_access', 'builder', 'builder_blocked', 'whoami_failed', 'revoked'];
/** Codes where re-typing the key and secret is the fix. */
const KEY_FIELD_CODES = ['bad_key', 'whoami_failed'];
const ADDRESS_PROBLEM_CODES = ['dns_error', 'unreachable', 'ssrf_blocked', 'tls_error', 'timeout', 'not_frappe'];

/** Banner title by error code: address problems must not blame the key. */
export function errorTitle(code: string): string {
  if (code === 'label_exists') return 'That name is already used';
  if (ADDRESS_PROBLEM_CODES.includes(code)) return 'We cannot reach this site';
  if (KEY_PROBLEM_CODES.includes(code)) return 'This key cannot be used';
  return 'The check did not pass';
}

/** Plain message for a failure plus the link to the step that fixes it. */
export function NextStepError({ title, text, code, goTo }: { title: string; text: string; code: string; goTo: (step: number) => void }) {
  const next = errorNext(code);
  return (
    <ErrorBox title={title}>
      {text}
      {next.step !== null ? (
        <>
          {' '}
          <button type="button" className="underline" onClick={() => goTo(next.step as number)}>{next.linkText}</button>
        </>
      ) : (
        <> {KEY_FIELD_CODES.includes(code) ? 'Check the key and secret, then try again.' : code === 'timeout' ? 'Try again in a minute.' : 'The check did not pass. Try again.'}</>
      )}
    </ErrorBox>
  );
}

export function ErrorBox({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Alert variant="destructive">
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>{children}</AlertDescription>
    </Alert>
  );
}
