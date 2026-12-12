import { lazy } from 'react';
import { Route } from 'react-router-dom';
import { GuardedPage } from '@/components/routing/GuardedPage';

const DecisionModelsPage = lazy(() =>
  import('./DecisionModelsPage').then((m) => ({ default: m.DecisionModelsPage }))
);
const DecisionPoliciesPage = lazy(() => import('./DecisionPoliciesPage'));
const DecisionPolicyEditor = lazy(() => import('./DecisionPolicyEditor'));
const DecisionCallDetail = lazy(() => import('./DecisionCallDetail'));
const SetupWizardPage = lazy(() => import('./setup/SetupWizardPage'));
const EvalSetsPage = lazy(() => import('./eval/EvalSetsPage'));
const EvalRunPage = lazy(() => import('./eval/EvalRunPage'));
const PolicyVersionsPage = lazy(() => import('./versions/PolicyVersionsPage'));
const ReplayPage = lazy(() => import('./replay/ReplayPage'));

/**
 * Every Decision Runtime route. Mounted once from App.tsx as `{decisionRoutes}`
 * inside `<Routes>`. Owned by lane L2; other lanes request changes.
 */
export const decisionRoutes = (
  <>
    <Route path="/decision-models" element={<GuardedPage requiredCapability="decision.admin"><DecisionModelsPage /></GuardedPage>} />
    <Route path="/decision-models/setup" element={<GuardedPage requiredCapability="decision.admin"><SetupWizardPage /></GuardedPage>} />
    <Route path="/decisions" element={<GuardedPage requiredCapability="decision.author"><DecisionPoliciesPage /></GuardedPage>} />
    <Route path="/decisions/new" element={<GuardedPage requiredCapability="decision.author"><DecisionPolicyEditor /></GuardedPage>} />
    <Route path="/decisions/:name" element={<GuardedPage requiredCapability="decision.author"><DecisionPolicyEditor /></GuardedPage>} />
    <Route path="/decision-policies" element={<GuardedPage requiredCapability="decision.author"><DecisionPoliciesPage /></GuardedPage>} />
    <Route path="/decision-policies/:name" element={<GuardedPage requiredCapability="decision.author"><DecisionPolicyEditor /></GuardedPage>} />
    <Route path="/decision-policies/:name/versions" element={<GuardedPage requiredCapability="decision.author"><PolicyVersionsPage /></GuardedPage>} />
    <Route path="/decision-policies/:name/replay" element={<GuardedPage requiredCapability="decision.author"><ReplayPage /></GuardedPage>} />
    <Route path="/decision-evals" element={<GuardedPage requiredCapability="decision.author"><EvalSetsPage /></GuardedPage>} />
    <Route path="/decision-evals/runs/:run" element={<GuardedPage requiredCapability="decision.author"><EvalRunPage /></GuardedPage>} />
    <Route path="/decision-evals/:set" element={<GuardedPage requiredCapability="decision.author"><EvalSetsPage /></GuardedPage>} />
    <Route path="/executions/decisions/:name" element={<GuardedPage requiredCapability="decision.run"><DecisionCallDetail /></GuardedPage>} />
  </>
);
