// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { Children, isValidElement, type ReactElement } from 'react';
import { hasPageAccess } from '@/lib/permissions/pageAccess';
import { isUsableDeployment } from '@/components/decision/policy/deploymentRow';
import { decisionRoutes } from './routes';

const ROLES: Record<string, string[]> = {
  viewer: ['agent.use', 'chat.view_own', 'data.records.view_own'],
  user: ['agent.use', 'chat.use', 'decision.run'],
  author: ['agent.use', 'decision.run', 'decision.author'],
  admin: ['agent.use', 'decision.run', 'decision.author', 'decision.admin'],
};

function routeGuards(): { path: string; cap: string }[] {
  const out: { path: string; cap: string }[] = [];
  Children.forEach((decisionRoutes as ReactElement<{ children: ReactElement[] }>).props.children, (route) => {
    if (!isValidElement(route)) return;
    const { path, element } = route.props as { path: string; element: ReactElement<{ requiredCapability?: string }> };
    out.push({ path, cap: element.props.requiredCapability ?? '' });
  });
  return out;
}

describe('decision routes are capability guarded before any page mounts', () => {
  const guards = routeGuards();
  it('every route declares a capability', () => {
    expect(guards.length).toBeGreaterThan(5);
    for (const g of guards) expect(g.cap, g.path).toMatch(/^decision\./);
  });
  it.each(Object.entries(ROLES))('%s sees exactly the routes its capabilities allow', (role, caps) => {
    for (const g of guards) {
      expect(hasPageAccess(caps, g.cap), `${role} ${g.path}`).toBe(caps.includes(g.cap) || (g.cap === 'decision.run' && caps.includes('decision.run')));
    }
  });
  it('a viewer reaches none of them', () => {
    expect(guards.some((g) => hasPageAccess(ROLES.viewer, g.cap))).toBe(false);
  });
});

describe('deployment pickers', () => {
  it('offers only enabled, non-unhealthy deployments', () => {
    expect(isUsableDeployment({ enabled: 1, health_status: 'healthy' })).toBe(true);
    expect(isUsableDeployment({ enabled: 1, health_status: '' })).toBe(true);
    expect(isUsableDeployment({ enabled: 0, health_status: 'healthy' })).toBe(false);
    expect(isUsableDeployment({ enabled: 1, health_status: 'error' })).toBe(false);
  });
});
