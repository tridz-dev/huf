# HUF Inference UI and IA plan

Goal: "HUF Inference: one wallet, any provider" is the primary, default option in every place a provider, model or key is chosen. Bring your own key (BYOK) stays fully supported, tucked under an "Advanced: use your own API key" disclosure. Scope is lean v1 (1-50 customers); nothing here adds backend beyond TODO U-01..U-08.

Canonical task list: `huf_gateway/docs/TODO.md`. Design: `huf_gateway/docs/plan.md`.

## 1. Principles (behavioral economics, applied honestly)

| Lever | Application | Guardrail |
|---|---|---|
| Default effect | Connect card is first, pre-selected, visually primary. BYOK is a collapsed disclosure. | BYOK is one click away, never removed or degraded. |
| Effort contrast | "Sign in with email, add credit from $5" vs the BYOK reality, stated neutrally as a fact line: "Own keys: one account, key and bill per provider." | No negative words about BYOK. State what it involves, not that it is bad. |
| Anchoring | Recharge presets $5 / **$10 Recommended** / $25 / $50; $10 pre-selected. Show "approx. N typical chats" under each. | Min recharge is $5 (plan). Estimates labeled "approx., varies by model". "Recommended" means the default size, not a discount; no fake strike-through prices or countdowns. |
| Loss-free framing | "Pay only for what you use. No subscription. Balance valid 12 months." | Plan: credit is non-withdrawable and expires after 12 months. Never say "stays in your wallet" without the 12-month limit; the recharge screen states "Credit is valid 12 months and is not withdrawable" in normal body text next to the pay button, not small print. |
| Endowed progress | Deferred. A setup checklist is extra UI with little value at 1-50 customers; the connect card itself is the next step. | Revisit after v1 if activation data says users stall. |
| Social proof | Deferred: no slots or placeholders in v1 code. At 1-50 customers there is no honest number worth showing. | Add later only with real, current figures. |
| Free trial credit | None. plan.md and goal.md defer free credit; no trial variant or flag is built in v1. | If the owner later approves a trial, it is a new ticket with its own copy. |
| Price clarity | Show the customer price per model up front and "See the cost of every call" linking to the usage page. | Prices come from `/v1/models` (U-04). Never claim "no markup": the gateway charges a per-model markup (plan.md pricing section). |

## 2. Information architecture

Primary mental model: Provider = HUF Inference (default). Models grouped by upstream provider inside it (Anthropic, OpenAI, Google, ...). Everything else is "Advanced".

Shared components (new, all under `frontend/src/components/hufInference/`):
- `ConnectWizard.tsx` (U-07): email, code, connected.
- `ConnectCard.tsx` (U-07): compact card used by every empty state. Props: `variant: "hero" | "inline" | "banner"`.
- `AdvancedByokDisclosure.tsx` (U-07): wrapper `<details>` with label "Advanced: use your own API key".
- `BalanceWidget.tsx` (U-08): balance, Recharge button, low-balance state.
- `RechargePresets.tsx` (U-08): $5 / $10 (Recommended) / $25 / $50 chips.
- `hufInferenceApi.ts` in `frontend/src/services/` (U-07).

Rules shared by all surfaces:
1. If not connected: show `ConnectCard` first; BYOK content below inside `AdvancedByokDisclosure` (collapsed by default, auto-expanded if the user already has a keyed provider). The disclosure label is neutral, not a warning; BYOK keeps every capability it has today.
2. If connected: HUF Inference shown as the pre-selected provider and default model source, with balance chip.
3. Users with existing BYOK providers are never forced to migrate; they get a single dismissible banner variant ("Try HUF Inference: one wallet for every model"). Dismissal is remembered per user and the banner does not come back.

## 3. Surfaces

### 3.1 Onboarding / setup (Home empty state)
Files: `frontend/src/pages/HomePage.tsx` (empty-state card currently links to `/providers`; entry point only), `frontend/src/components/hufInference/ConnectCard.tsx`.

```
+----------------------------------------------------------+
|  Get your first agent running                            |
|                                                          |
|  +----------------------------------------------------+  |
|  |  HUF Inference        (Recommended)                |  |
|  |  One wallet, any provider.                         |  |
|  |  Claude, GPT, Gemini and more. No API keys.        |  |
|  |  [ you@company.com            ] [ Continue ]       |  |
|  |  Sign in with email, add credit from $5.           |  |
|  |  Pay as you go. No subscription.                   |  |
|  +----------------------------------------------------+  |
|  > Advanced: use your own API key                        |
+----------------------------------------------------------+
```
Copy:
- Title: "One wallet, any provider"
- Body: "Use Claude, GPT, Gemini and more with a single balance. No API keys to create."
- Primary CTA: "Continue with email"
- Effort line: "Sign in with a 6-digit email code, then add credit from $5."
- Disclosure: "Advanced: use your own API key" expands to existing provider form link: "Add a provider with your own key. One account, key and bill per provider."

### 3.2 AI Provider settings
Files: `frontend/src/pages/AiProvidersPage.tsx`, `AiProvidersPageWrapper.tsx`, `contexts/AiProvidersContext.tsx`, `components/AiProvidersHeaderActions.tsx`, `components/providers/ProviderBrandSelect.tsx`, `utils/providerBrands.ts`, `data/provider-brands.json` (brand from U-01).

Layout: pinned first card "HUF Inference" (always on top, badge "Recommended", balance chip when connected). Existing provider list below under heading "Your own API keys" inside the disclosure. Header action "Add provider" moves into the disclosure; ProviderBrandSelect lists `huf-inference` first and hides it from the BYOK flow once connected.

```
AI Providers
+--------------------------------------------------------+
| HUF Inference  [Recommended]      Balance $8.42 [Recharge] |
| 24 models from 4 providers - Usage -> - Disconnect      |
+--------------------------------------------------------+
v Advanced: use your own API key
   OpenAI      key set      [Edit]
   Anthropic   key set      [Edit]
   [ + Add provider ]
```
Disconnected card copy: "Connect HUF Inference. One wallet, any provider." CTA "Connect".

### 3.3 Agent creation and settings model picker
Files: `pages/AgentFormPage.tsx`, `components/agent/tabs/SetupTab`, `components/agent/create/AgentCreateCard.tsx`, `ProviderModelDialogs.tsx` (inline add provider/model), `useAgentOptions` hook, `services/agentForm/agentFormApi.ts` (`getWorkspaceDefaultModel`), `pages/AgentSettingsPage.tsx`, `components/agent/GeneralTab.tsx`.

Behavior:
- Default provider for new agents = HUF Inference when connected (workspace default model points at it); otherwise AgentCreateCard shows `ConnectCard variant="inline"` in place of the model field with BYOK disclosure below.
- Model dropdown groups: "HUF Inference" (first, recommended model marked "Recommended"), then "Your own keys" group (collapsed label).
- `ProviderModelDialogs` "Add provider" dialog: first tab "HUF Inference (recommended)", second tab "Use your own API key".

```
Model
[ HUF Inference  v ] [ Claude Sonnet 4.5 (Recommended) v ]
  ~$0.02 per typical chat  - Balance $8.42
  > Advanced: use your own API key
```
Microcopy: "Billed from your HUF Inference wallet. See cost per call on the Usage page."
Not connected: "Connect HUF Inference to pick a model, or use your own key below."

### 3.4 Hub (simple hub and conversation)
Files: `pages/HubSimplePage.tsx`, `components/hub/HubConversationView.tsx`, `components/hub/hubSentinels.ts` (`HUB_PROVIDER_KEY_SENTINEL`), `components/chat/shell/providerKey.ts`, backend `huf/ai/hub_api.py::get_provider_status`, `huf/ai/app_seeding/hub_orchestrator.py`.

- Missing-key state, today a key prompt, becomes `ConnectCard variant="hero"` with the same copy as 3.1; BYOK key entry sits in the disclosure.
- `get_provider_status` response gains `huf_inference: {connected, balance_usd}` (U-03 data) so the hub can render the right state.
- Orchestrator picks HUF Inference first when connected (preferred default), else first keyed provider as today.

```
Hub
 "To start chatting, connect a model source."
 [ HUF Inference  Recommended ]  one wallet, any provider  [Continue]
 > Advanced: use your own API key
```

### 3.5 Chat model picker
Files: `components/chat/ChatAgentPicker.tsx` (agent picker, no model picker exists), chat shell `components/chat/shell/providerKey.ts`.
v1: no new per-message model picker (lean). Add only (a) a balance chip in the chat header via `BalanceWidget` compact mode, (b) the 402 inline message with Recharge button (U-06 copy). Revisit a model switcher after v1.

Low balance copy (from U-06 error copy): "Your HUF Inference balance is used up. [Recharge $10] and continue where you left off." Frame as continuation, not failure.

### 3.6 Desktop
No dedicated desktop component found in the HUF map; the desktop app reuses the React frontend. Plan: no separate work; verify in U-09 that recharge opens in the system browser (external link) and that the email-code sign-in works there. Open item Q2: confirm desktop shell location before U-09.

### 3.7 Balance, recharge, usage
Files: `components/hufInference/BalanceWidget.tsx`, `RechargePresets.tsx`, `pages/HufInferenceUsagePage.tsx`, route registration file (U-08).

```
Recharge
 ( ) $5   (*) $10 Recommended   ( ) $25   ( ) $50
 approx. 400 typical chats at $10 (varies by model).
 Credit is valid 12 months and is not withdrawable.
 [ Recharge $10 ]   opens secure checkout in a new tab
```
Microcopy: "Pay only for what you use. Balance valid 12 months." Low-balance state (< $2): amber chip "Low balance" with one-click "Recharge $10". Usage page title "Usage": group by model, agent, run, day.

## 4. Copy bank

| Key | Text |
|---|---|
| headline | One wallet, any provider |
| sub | Claude, GPT, Gemini and more. One balance, no API keys. |
| badge | Recommended |
| cta_connect | Continue with email |
| effort | Sign in with a 6-digit email code, then add credit from $5 |
| lossfree | Pay only for what you use. Balance valid 12 months. |
| min | From $5. No subscription. |
| terms | Credit is valid 12 months and is not withdrawable. |
| advanced | Advanced: use your own API key |
| advanced_help | Uses your own account, key and bill with each provider. Fully supported. |
| connected | Connected. {{n}} models ready. |
| otp_sent | We sent a 6-digit code to {{email}}. |
| low_balance | Low balance: ${{x}} left |
| recharge_hint | Recharge $10 to keep going |

## 5. Implementation tasks (map to TODO.md)

| ID | UI work | Files |
|---|---|---|
| U-01 | Brand `huf-inference` listed first via its position in the brand JSON (no component change) | `frontend/src/data/provider-brands.json`, `huf/ai/provider_brands.json` |
| U-03 | Backend data for UI: balance, connect state | `huf/ai/huf_inference/api.py` |
| U-06 | Low-balance error copy with Recharge hint | `huf/ai/providers/errors.py`, `huf/ai/graph/error_copy.py` |
| U-07 | ConnectWizard, ConnectCard, AdvancedByokDisclosure; entry points in Home, Hub, AiProviders | `components/hufInference/*`, `services/hufInferenceApi.ts`, `pages/HomePage.tsx`, `pages/HubSimplePage.tsx`, `pages/AiProvidersPage.tsx` |
| U-08 | BalanceWidget, RechargePresets, usage page (components only; placing the chip in pages is U-10) | `components/hufInference/BalanceWidget.tsx`, `components/hufInference/RechargePresets.tsx`, `pages/HufInferenceUsagePage.tsx`, route file |
| U-10 | Defaults: agent form default and grouped model dropdown, hub provider status and orchestrator preference, balance chip in AiProviders card and chat header | see TODO.md U-10 |
| U-09 | End-to-end: default selection in agent form and hub, verify BYOK unaffected, desktop check | verification only |

U-10 was added to TODO.md (wave 5, after U-07 and U-08) to cover the agent form, hub backend and chip placement that no earlier task owned.

## 6. Measuring (cheap)
Track via gateway data only: connect completions, first recharge amount distribution (does $10 anchor win), time from install to first call. No new analytics in HUF.

## 7. Open questions for the owner
- Q1: Where does the desktop shell live and does it need its own entry? (Checked in U-09.)
- Q2: Confirm U-10 scope (touches `hub_api.py` and `hub_orchestrator.py`).

Settled in review: no free trial credit and no social-proof slots in v1 (both deferred by plan.md); no setup checklist.
