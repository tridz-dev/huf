import { describe, expect, it } from 'vitest';
import { defaultIntegrationServiceFormValues, integrationServiceFormSchema } from './types';

const withUrl = (documentation_url: string) => ({
  ...defaultIntegrationServiceFormValues,
  service_name: 'my-service',
  documentation_url,
});

describe('integrationServiceFormSchema documentation_url', () => {
  it.each(['https://example.com/docs', ''])('accepts %j', (url) => {
    expect(integrationServiceFormSchema.safeParse(withUrl(url)).success).toBe(true);
  });

  it('accepts an omitted url', () => {
    const rest: Record<string, unknown> = { ...withUrl('') };
    delete rest.documentation_url;
    expect(integrationServiceFormSchema.safeParse(rest).success).toBe(true);
  });

  it.each(['not a url', 'example.com'])('rejects %j', (url) => {
    const r = integrationServiceFormSchema.safeParse(withUrl(url));
    expect(r.success).toBe(false);
    if (!r.success) expect(r.error.issues[0].path).toEqual(['documentation_url']);
  });
});
