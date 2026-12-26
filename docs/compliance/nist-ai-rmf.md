# NIST AI RMF alignment

> **Readiness self-assessment, not a certification or audit report. Dated 2026-12-26.**

Label: NIST AI RMF 1.0 (AI 100-1) and Generative AI Profile (AI 600-1) alignment mapping, self-assessed.

Huf is a platform for building agents. Most AI RMF outcomes belong to the organization that deploys a specific agent for a specific purpose. The tables split what Huf provides from what the deployer must decide.

## GOVERN

| Outcome | What Huf provides | Deployer responsibility | Status |
|---|---|---|---|
| GV-1 Policies and legal requirements | This pack; eu-ai-act-transparency.md | AI use policy, legal review | Partial |
| GV-2 Accountability and roles | Huf roles and permissions (huf/huf/doctype/huf_role/, huf_role_permission/) | Name an owner per agent | Partial |
| GV-3 Diversity, equity and inclusion in teams | — | Organizational | Operator |
| GV-4 Risk culture, incident sharing | risk-register.md | Internal reporting | Partial |
| GV-5 Engagement with affected parties | Feedback on runs (huf/huf/doctype/agent_run_feedback/) | Collect and act on feedback | Partial |
| GV-6 Third-party risk | docs/privacy/external-providers.md; per-agent model allow-list (agent_allowed_model/) | Provider contracts, model choice | Partial |

## MAP

| Outcome | What Huf provides | Deployer responsibility | Status |
|---|---|---|---|
| MP-1 Context and intended use | Agent instructions, tools and knowledge are explicit records (agent/, agent_tool/, agent_knowledge/) | Document intended use and prohibited uses per agent | Partial |
| MP-2 Categorization | — | Decide if a use is high-risk (see EU AI Act file) | Operator |
| MP-3 Benefits and costs | Cost tracking (docs/llm-cost-tracking.md; ai_billed_cost/) | Business case | Partial |
| MP-4 Third-party components | Provider and model catalogue (ai_provider/, ai_model/, huf/ai/model_catalogue.py) | Review models | Partial |
| MP-5 Impacts on people | — | Impact assessment | Operator |

## MEASURE

| Outcome | What Huf provides | Deployer responsibility | Status |
|---|---|---|---|
| MS-1 Metrics chosen | Evaluation datasets, runs and gates (evaluation_dataset/, evaluation_run/, evaluation_gate/; huf/ai/evals/; docs/evals.md) | Define metrics and thresholds per agent | Implemented (tooling) |
| MS-2 Trustworthiness evaluated | LLM-judge and assertions (huf/ai/evals/judge.py, assertions/); decision eval sets (decision_eval_set/) | Run before release, record results | Partial |
| MS-3 Tracking over time | Run analytics rollups (agent_run_analytics_rollup/); trace spans; scheduled evals (evaluation_schedule/) | Review trends | Partial |
| MS-4 Feedback on measurement | agent_run_feedback/ | Act on feedback | Partial |

## MANAGE

| Outcome | What Huf provides | Deployer responsibility | Status |
|---|---|---|---|
| MG-1 Risk prioritised and treated | risk-register.md | Accept or treat residual risk | Partial |
| MG-2 Strategies to maximise benefit, minimise harm | Tool confirmation and approvals (huf/ai/tool_confirmation/, agent_tool_confirmation/, agent_execution_approval/, external_action_approval/); run budgets (huf/ai/run_budget.py) | Require approvals for consequential actions | Implemented (tooling) |
| MG-3 Third-party risk managed | Provider resilience (docs/architecture/provider-resilience.md) | Fallback providers, contracts | Partial |
| MG-4 Response and recovery | Stop runs (huf/ai/run_control.py); disable agent or provider; revoke API keys | Incident plan, communication | Partial |

## Generative AI Profile (AI 600-1) highlights

| GAI risk | Huf mitigation in repo | Remaining |
|---|---|---|
| Confabulation | Knowledge retrieval with retrieval logs (knowledge_retrieval_log/); evals | Users must verify outputs; no grounding score shown by default |
| Information security (prompt injection, tool misuse) | Tool confirmation, execution profiles and sandbox policy (execution_profile/), SSRF guard, network access policies | Indirect prompt injection from retrieved content is not fully preventable |
| Data privacy | Telemetry redaction by default; retention jobs; per-agent message retention | DSAR tooling gap; providers may retain prompts per their terms |
| Harmful or dangerous content | Provider-side safety filters; approved responses (approved_response/) | No built-in content classifier |
| Human-AI configuration (over-reliance) | Drafts and approvals; human handoff in channels (huf/ai/channels/handoff.py) | Deployer UX and training |
| Value chain and component integration | Provider inventory, model allow-lists | Provider assurance |
| Intellectual property | — | Deployer checks training-data and output terms |
| Environmental | Token and cost tracking | No energy reporting |
| Information integrity | Optional disclosure footer on Telegram Business replies (huf/ai/gateway_adapters/telegram_business_agent.py) | No content provenance (C2PA) or watermarking |
