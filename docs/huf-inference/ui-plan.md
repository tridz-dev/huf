# HUF Inference UI and IA plan

Goal: "HUF Inference: one wallet, any provider" is the primary, default option in every place a provider, model or key is chosen. Bring your own key (BYOK) stays fully supported, tucked under an "Advanced: use your own API key" disclosure. Scope is lean v1 (1-50 customers); nothing here adds backend beyond TODO U-01..U-08.

Canonical task list: `huf_gateway/docs/TODO.md`. Design: `huf_gateway/docs/plan.md`.

## 1. Principles (behavioral economics, applied honestly)

| Lever | Application | Guardrail |
|---|---|---|
| Default effect | Connect card is first, pre-selected, visually primary. BYOK is a collapsed disclosure. | BYOK is one click away, never removed or degraded. |
| Effort contrast | "1 step: email + code" vs the BYOK reality, stated neutrally as a fact line: "Own keys: one account, key and bill per provider." | No negative words about BYOK. State what it involves, not that it is bad. |
| Anchoring | Recharge presets $5 / **$10 Recommended** / $25 / $50; $10 pre-selected. Show "about N typical chats" under each. | Min recharge is $5 (plan). Estimates labeled "approx". |
| Loss-free framing | "Unused balance stays in your wallet. Pay only for what you use. No subscription." | Plan: credit is non-withdrawable and expires after 12 months; show "valid 12 months" in small print, never hide it. |
| Endowed progress | Checklist "Setup 2 of 4" counts Account created and Install ready as done on arrival: [x] HUF installed, [x] Workspace ready, [ ] Connect, [ ] First agent run. | Real steps only. |
| Social proof | Placeholder slots `{{social_proof_count}}` ("Teams using HUF Inference: N") and `{{social_proof_quote}}`. Render only if the owner supplies real numbers; otherwise hidden. | No fabricated figures. |
| Free trial credit | Slot `{{trial_credit_usd}}` in copy variants below. **Plan currently says no free credit at launch** (goal.md deferred list). Ship copy variant A (no credit); variant B is enabled only if the owner approves a trial and G-side supports it. | Needs owner decision, tracked as open question Q1. |
| Reciprocity and clarity | Show the exact price per model with "no markup surprises: you see the cost of every call" linking to the usage page. | Prices come from `/v1/models` (U-04). |

## 2. Information architecture

Primary mental model: Provider = HUF Inference (default). Models grouped by upstream provider inside it (Anthropic, OpenAI, Google, ...). Everything else is "Advanced".

Shared components (new, all under `frontend/src/components/hufInference/`):
- `ConnectWizard.tsx` (U-07): email, code, connected.
- `ConnectCard.tsx` (U-07): compact card used by every empty state. Props: `variant: "hero" | "inline" | "banner"`.
- `AdvancedByokDisclosure.tsx` (U-07): wrapper `<details>` with label "Advanced: use your own API key".
- `BalanceWidget.tsx` (U-08): balance, Recharge button, low-balance state.
- `RechargePresets.tsx` (U-08): $5 / $10 (Recommended) / $25 / $50 chips.
- `SetupProgress.tsx` (U-07): endowed-progress checklist.
- `hufInferenceApi.ts` in `frontend/src/services/` (U-07).

Rules shared by all surfaces:
1. If not connected: show `ConnectCard` first; BYOK content below inside `AdvancedByokDisclosure` (collapsed by default, auto-expanded if the user already has a keyed provider).
2. If connected: HUF Inference shown as the pre-selected provider and default model source, with balance chip.
3. Users with existing BYOK providers are never forced to migrate; they get a single dismissible banner variant ("Try HUF Inference: one wallet for every model").

## 3. Surfaces

### 3.1 Onboarding / setup (Home empty state)
Files: `frontend/src/pages/HomePage.tsx` (empty-state card currently links to `/providers`; entry point only), `frontend/src/components/hufInference/ConnectCard.tsx`, `SetupProgress.tsx`.

```
+----------------------------------------------------------+
|  Get your first agent running                  Setup 2/4 |
|  [x] HUF installed  [x] Workspace ready                  |
|  [ ] Connect models [ ] Run your first agent             |
|                                                          |
|  +----------------------------------------------------+  |
|  |  HUF Inference        (Recommended)                |  |
|  |  One wallet, any provider.                         |  |
|  |  Claude, GPT, Gemini and more. No API keys.        |  |
|  |  [ you@company.com            ] [ Continue ]       |  |
|  |  1 step: email + code.  Pay as you go, from $5.    |  |
|  |  Unused balance stays in your wallet.              |  |
|  +----------------------------------------------------+  |
|  > Advanced: use your own API key                        |
+----------------------------------------------------------+
```
Copy:
- Title: "One wallet, any provider"
- Body: "Use Claude, GPT, Gemini and more with a single balance. No API keys to create."
- Primary CTA: "Continue with email" (variant B with trial: "Start with ${{trial_credit_usd}} free credit")
- Effort line: "1 step: email and a 6-digit code."
- Disclosure: "Advanced: use your own API key" expands to existing provider form link: "Add a provider with your own key. One account, key and bill per provider."
- Social proof (optional): "{{social_proof_count}} teams use HUF Inference"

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
Not connected: "Connect HUF Inference to pick a model. 1 step."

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
No dedicated desktop component found in the HUF map; the desktop app reuses the React frontend. Plan: no separate work; verify the connect flow opens recharge in the system browser (external link) and OTP works offline-first-run. Open item Q2: confirm desktop shell location before U-09.

### 3.7 Balance, recharge, usage
Files: `components/hufInference/BalanceWidget.tsx`, `RechargePresets.tsx`, `pages/HufInferenceUsagePage.tsx`, route registration file (U-08).

```
Recharge
 ( ) $5   (*) $10 Recommended   ( ) $25   ( ) $50
 about 400 typical chats at $10. Valid 12 months.
 [ Recharge $10 ]   opens secure checkout in a new tab
```
Microcopy: "Unused balance stays in your wallet." Low-balance state (< $2): amber chip "Low balance" with one-click "Recharge $10". Usage page title "Usage": group by model, agent, run, day.

## 4. Copy bank

| Key | Text |
|---|---|
| headline | One wallet, any provider |
| sub | Claude, GPT, Gemini and more. One balance, no API keys. |
| badge | Recommended |
| cta_connect | Continue with email |
| cta_connect_trial | Start with ${{trial_credit_usd}} free credit (only if approved) |
| effort | 1 step: email and a 6-digit code |
| lossfree | Pay as you go. Unused balance stays in your wallet. |
| min | From $5. No subscription. |
| advanced | Advanced: use your own API key |
| advanced_help | One account, key and bill per provider. Fully supported. |
| connected | Connected. {{n}} models ready. |
| otp_sent | We sent a 6-digit code to {{email}}. |
| low_balance | Low balance: ${{x}} left |
| recharge_hint | Recharge $10 to keep going |

## 5. Implementation tasks (map to TODO.md)

| ID | UI work | Files |
|---|---|---|
| U-01 | Brand `huf-inference` listed first in brand select | `data/provider-brands.json`, `utils/providerBrands.ts`, `components/providers/ProviderBrandSelect.tsx` (ordering only, if allowed by U-01 scope; else escalate) |
| U-03 | Backend data for UI: balance, connect state, `get_provider_status` extension | `huf/ai/huf_inference/api.py`, `huf/ai/hub_api.py` (escalate: outside current U-03 scope) |
| U-06 | Low-balance error copy with Recharge hint | `huf/ai/providers/errors.py`, `huf/ai/graph/error_copy.py` |
| U-07 | ConnectWizard, ConnectCard, AdvancedByokDisclosure, SetupProgress; entry points in Home, Hub, AiProviders | `components/hufInference/*`, `services/hufInferenceApi.ts`, `pages/HomePage.tsx`, `pages/HubSimplePage.tsx`, `pages/AiProvidersPage.tsx` |
| U-08 | BalanceWidget, RechargePresets, usage page | `components/hufInference/BalanceWidget.tsx`, `pages/HufInferenceUsagePage.tsx` |
| U-09 | End-to-end: default selection in agent form and hub, verify BYOK unaffected | verification only |

Gaps not covered by current U-xx file scopes (propose new tickets or widen scope via escalation): agent form defaulting and grouped model dropdown (`AgentFormPage.tsx`, `SetupTab`, `AgentCreateCard.tsx`, `ProviderModelDialogs.tsx`, `useAgentOptions`), chat header chip, `hub_api.py::get_provider_status`, `hub_orchestrator.py` preference. Suggested ticket **U-10 Defaults in agent form and hub** (Size M, depends U-07, U-08).

## 6. Measuring (cheap)
Track via gateway data only: connect completions, first recharge amount distribution (does $10 anchor win), time from install to first call. No new analytics in HUF.

## 7. Open questions for the owner
- Q1: Free trial credit? Plan says none at launch; copy is ready for either.
- Q2: Where does the desktop shell live and does it need its own entry?
- Q3: Real social-proof numbers or quotes available at launch? Otherwise hidden.
- Q4: Approve the U-10 ticket and the `hub_api.py` / `hub_orchestrator.py` scope widening.
