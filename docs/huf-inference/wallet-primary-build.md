# HUF Wallet primary: build spec

Status: approved for build. Owner: UX/planning. PR: tridz-dev/huf#1248 (branch `feat/huf-inference-ui`).
Supersedes the IA in `ui-plan.md` sections 2-3 where they differ; `ui-plan.md` principles (section 1) and honesty guardrails still apply.

Approved mockups: `huf_gateway/docs/mockups/wallet-primary/` (01-landing, 01-landing-mobile, 02-connected, 03-setup-code, 04-own-keys, 05-agent-model-picker, 06-new-agent-no-provider, 06b, 06d, 06e, 06c, 06f). Logo sources: `wallet-primary/sources.md`.

## 1. Decisions

### D1. Setup is a centered Dialog, not a right-side Sheet

The 06b/06d/06e mockups drew the wallet setup as a right-side sheet, while 03-setup-code drew the same flow as a centered dialog and Razorpay Checkout always opens centered. That mismatch is what made the path feel like two different products.

What the HUF design system has:

- `components/ui/dialog.tsx`: centered modal, full-screen below `sm`, used by 73 files. Every create/connect/add flow in the app uses it (`ProviderModelDialogs`, `CreateSourceDialog`, `AddContentDialog`, `ConnectAgentDialog`).
- `components/ui/sheet.tsx`: exists, but every one of its ~20 users is an inspector or detail panel next to content the user keeps looking at (`RecordDrawer`, `DocumentDetailSheet`, `MessageDetailSheet`, `FlowVersionHistoryDrawer`, `SourceHistorySheet`, `SettingsSheet`). No create or payment flow uses it.

Decision: the wallet setup and every top-up use `Dialog` (`DialogScrollContent` from `dialog-scroll.tsx` for the body). The Sheet is not justified here: setup is a short blocking task, not a side panel, and the next surface (Razorpay) is centered. One shape, one position, from the first click to the payment receipt. Mockups 06b/06d/06e are read for their content and steps only; their position is overridden by this decision.

### D2. One flow, two entry modes

`WalletSetupDialog` serves both:

| mode | when | steps |
|---|---|---|
| `setup` | not connected (landing CTA, promo card "Start with $10 credit", own-keys callout "Try it", hub/home empty state) | 1 Account (email + amount) -> 2 Payment (code, then Razorpay) |
| `topup` | connected (Recharge on /ai, empty-wallet card "Add $10 credit", chat 402 "Recharge", balance chip) | single step: amount -> Razorpay |

The step bar shows "Account" and "Payment" in `setup`; `topup` has no step bar. 03-setup-code's 3-step version is retired; the 2-step version (06b) is canonical.

### D3. Transition (the part that must feel like one motion)

```
[Dialog: Step 1 Account]  email + amount, "You will receive $10.00 in credit, with "Credit $10.00 + processing fee $0.80 = $10.80" shown below it", Continue
        | request_otp
[Dialog: Step 2 Payment]  "Check your email", 6 OTP boxes, "After you confirm, payment opens for $10."
        | 6th digit typed -> verify_and_connect (auto, no extra button)
[Dialog: same step]       status row: (check) Verified · Opening secure payment...   (inputs disabled)
        | create_recharge_order -> load checkout.js -> new Razorpay(...).open()
[Razorpay Checkout, centered, its own backdrop over the still-visible dialog]
        | handler(payment)                         | ondismiss / payment.failed
[Dialog: status] Confirming payment...             [Dialog: step 2] inline note "Payment was not completed. You can try again."
        | poll get_balance until it rises (<=30s)       + button "Try payment again" (account stays connected)
[Dialog closes] -> toast "HUF Wallet ready · $10.00 credit" -> onComplete() -> caller fills the model / refreshes balance
```

Rules:

- The dialog never closes between steps and never navigates. The agent form underneath keeps its state (no draft save; the "Agent saved" chip in 06b is dropped).
- Radix focus trap vs the Razorpay iframe: while the phase is `paying`, render `<Dialog modal={false}>` and `preventDefault` on `onInteractOutside`, `onPointerDownOutside` and `onEscapeKeyDown`, so focus and clicks reach Razorpay's iframe and the dialog cannot be dismissed behind it. Razorpay's own backdrop dims the dialog (matches 06e). Must be verified in a real browser by typing a test card (see T16). Fallback if that fails: close the Dialog just before `open()`, then reopen it in `confirming` or `retry` state from the Razorpay callbacks.
- The close (X) is disabled during `verifying`, `opening`, `paying`, `confirming`.
- If the balance has not risen after 30 s: close the dialog anyway with toast "Payment received. Your credit will appear in a moment." and still call `onComplete` (webhook lag is normal).
- Fallback when the gateway lacks the key-authed order endpoint (HTTP 404 from `create_recharge_order`): open the existing hosted link (`get_recharge_link`) in a new tab, show "Finish payment in the new tab" in the dialog, and poll the same way.
- Gateway mock mode (`mock: true` in the order): call `complete_mock_payment(order_id)` instead of opening Razorpay, then confirm as normal. Used for e2e on benches without Razorpay keys.
- Success after a `setup` with an amount: toast `toast_ready`; after `topup`: `toast_topup`. Credit amount comes from the order response (`credit_usd_micros`) when present, else the chosen amount (the fee is added on top).

### D4. Fee display (owner decision pending)

Show "You will receive $X in credit" wherever an amount is chosen, the same as today. One constant and one function, in one file:

```ts
// frontend/src/components/hufInference/walletCopy.ts
export const RECHARGE_FEE_BPS = 500; // display-only estimate; the gateway order response is authoritative
export const creditFor = (usd: number) => usd; // full credit, fee on top
```

The gateway already deducts `RechargeFeeBps` (default 10%) and will return `credit_usd_micros` with each order, so after the order is created the dialog shows the server's number. Open question for the owner: the hosted recharge page states "18% GST is added at checkout"; the in-app copy must say the same once the decision lands (copy key `gst_note`, currently empty and not rendered).

### D5. Navigation

- Sidebar (Library group): the "Providers" entry becomes "AI" with a small "Wallet" tag (Badge `pill-info`), icon `Wallet` (lucide), url `/ai`. It is active on `/ai*` and on `/providers*`.
- `/ai`: not connected -> landing (01, 01-mobile); connected -> wallet dashboard (02).
- Own keys stay one level down at the existing `/providers` route (no route rename: 15+ internal links and `?configure=` / `?starter=` query params keep working). Page title "Own API keys", breadcrumb "AI > Own API keys" (04). The Settings rail entry "AI providers & models" stays, pointing at `/providers`.
- Header: a wallet chip with the balance (`$9.00`) next to the bell when connected; click goes to `/ai`. Amber when below the low-balance threshold.
- Product name in UI copy is "HUF Wallet". The AI Provider record name stays `HUF Inference` (data, not copy).

### D6. Model picker

- Agent create card, no usable model: `WalletPromoCard` replaces the model field (06). Not connected -> promo; connected with $0 -> empty state (06f). After `onComplete`, the card is replaced by the selected-model row (06c): logo, model id, "via HUF Wallet · default", pill "Ready", link "Change model".
- Agent settings (SetupTab) and create card with models: "Model source" and "Model" side by side (05). Source options grouped: "HUF Wallet" (tag "Default", right meta "$9.00 left"), then "Your own API keys" (one row per keyed provider with model count), footer link "Need another provider? Add your own key". Model options show a short right-side hint where known (Most capable, Fastest, Low cost) from a static map in `walletCopy.ts`.
- Default wallet model: `claude-sonnet-5-5` if present in the HUF Inference catalog, else the first chat model of that provider.

### D7. Logos

Monochrome simple-icons paths (CC0), inlined in `ProviderLogos.tsx`, `currentColor`, 20-22px, each with `aria-label` and `title`: openai, anthropic, deepseek, zdotai (GLM), moonshotai (Kimi). Copy the paths from mockup `06-new-agent-no-provider/index.html`. No npm dependency.

### Out of scope (v1)

Token estimates ("About 2.1M tokens on Claude Sonnet"), invoice PDF download, auto-recharge UI, social proof, free credit, desktop-specific work.

## 2. Component map

| Component / module | File | New/changed | Used by |
|---|---|---|---|
| Copy, fee, presets, model hints | `frontend/src/components/hufInference/walletCopy.ts` | new | everything below |
| Wallet store (status, balance, refresh) | `frontend/src/components/hufInference/walletStore.ts` | new, `useSyncExternalStore` | chip, page, picker, promo card, dialog |
| API client | `frontend/src/services/hufInferenceApi.ts` | add `createRechargeOrder`, `completeMockPayment`, `getHufPayments` | store, checkout hook |
| Razorpay loader | `frontend/src/lib/payments/razorpayCheckout.ts` | new | checkout hook |
| Provider logos | `frontend/src/components/hufInference/ProviderLogos.tsx` | new | promo card, landing, dashboard, picker |
| Checkout state machine | `frontend/src/components/hufInference/useWalletCheckout.ts` | new | dialog |
| Amount picker ($5 / $10 Recommended / $25 / Other) | `frontend/src/components/hufInference/RechargePresets.tsx` | rewritten | dialog |
| Setup/top-up dialog | `frontend/src/components/hufInference/WalletSetupDialog.tsx` | new | all entry points |
| Header chip | `frontend/src/components/hufInference/WalletChip.tsx` + `layouts/UnifiedHeader.tsx` | new / changed | app header |
| Promo / empty card | `frontend/src/components/hufInference/WalletPromoCard.tsx` | new | agent create, hub, home |
| AI page | `frontend/src/pages/AiWalletPage.tsx`, `components/hufInference/wallet/{WalletLanding,WalletDashboard,ReceiptsDialog}.tsx` | new | route `/ai` |
| Recharge surfaces | `BalanceWidget.tsx`, `RechargeButton.tsx`, `rechargeAction.ts`, `components/chat/ChatErrorCard.tsx` | changed to open `topup` dialog | chat, usage page |
| Own keys page | `pages/AiProvidersPage.tsx`, `components/settings/ProviderModelTabs.tsx` | changed | `/providers` |
| Model source picker | `components/agent/tabs/SetupTab.tsx`, `components/ui/combobox.tsx` (option groups) | changed | agent settings |
| Agent create | `components/agent/create/AgentCreateCard.tsx`, `pages/AgentFormPage.tsx` | changed | `/agents/new` |
| Retired | `ConnectWizard.tsx`, `ConnectCard.tsx` | deleted in T16 once unused | - |
| Backend proxy | `huf/ai/huf_inference/api.py`, `client.py` | add `create_recharge_order`, `complete_mock_payment`, `get_payments` | API client |
| Gateway | `huf_gateway`: `POST /account/recharge/order` (key auth, no Turnstile) | new | backend proxy |

`create_recharge_order` reply (gateway and HUF proxy, same shape): `{order_id, key_id, amount, currency, base_paise, gst_paise, credit_usd_micros, fee_usd_micros, mock?}`.

`useWalletCheckout` phases: `idle | sending_code | code | verifying | opening | paying | confirming | retry | link_pending | done | error`.

## 3. Copy keys

All user-facing strings live in `WALLET_COPY` in `walletCopy.ts` (templates use `{name}`; `fmt(key, vars)` fills them). Tests assert against these keys, not literals.

| Key | Text |
|---|---|
| brand | HUF Wallet |
| nav_ai | AI |
| nav_ai_tag | Wallet |
| landing_title | One wallet.\nEvery leading model. |
| landing_sub | Add credit once and use the best models across HUF. No API keys, no subscriptions, no surprises. |
| landing_cta | Set up HUF Wallet |
| landing_hint | {recommended} recommended · add credit from {min} · pay only for what you use |
| feature_models_title / _body | One wallet, many models / OpenAI, Anthropic, DeepSeek, GLM, Kimi and more from one balance. |
| feature_payg_title / _body | Pay as you go / No subscriptions. You only pay for what your agents use. |
| feature_nokeys_title / _body | No API keys to manage / Nothing to create, paste or rotate with each provider. |
| feature_everywhere_title / _body | Use it everywhere / Agents, chat, flows and workflows all draw from the same wallet. |
| how_title | How it works |
| how_1_title / _body | Enter your email / Confirm with a 6-digit code. |
| how_2_title / _body | Add credit / {recommended} recommended, from {min}. |
| how_3_title / _body | Start building / Pick any model and go. |
| own_keys_prompt / own_keys_link | Prefer your own API keys? / Add them here |
| terms | By continuing you agree to the HUF Wallet Terms. |
| validity | Credit is valid 12 months and is not withdrawable. |
| promo_title | One wallet for every model |
| promo_body | Use OpenAI, Anthropic, DeepSeek, GLM and Kimi models with a single HUF Wallet. No API keys to manage. |
| promo_cta | Start with {amount} credit |
| change_amount | Change amount at checkout |
| use_own_key | Use your own API key |
| empty_title | Add credit to continue |
| empty_body | Your HUF Wallet is empty. One top-up works across every model. |
| empty_cta | Add {amount} credit |
| step_account / step_payment | Account / Payment |
| step_of | Step {n} of {total} |
| setup_title | Set up your wallet |
| setup_sub | Add your email and a starting amount. |
| email_label / amount_label | Email / Amount |
| amount_other / amount_recommended | Other / Recommended |
| amount_min_error | Minimum is {min}. |
| receive_credit | You will receive {credit} in credit |
| gst_note | (empty until owner decision; not rendered when empty) |
| continue | Continue |
| setup_footnote | Prepaid, no subscription. Pay only for what your agents use. |
| code_title | Check your email |
| code_sub | Enter the 6-digit code sent to {email}. |
| code_change | Change |
| code_payment_note | After you confirm, payment opens for {amount}. |
| resend | Resend code |
| resend_in | Resend in {time} |
| verified | Verified |
| opening_payment | Opening secure payment... |
| confirming | Confirming payment... |
| payment_retry_note | Payment was not completed. You can try again. |
| payment_retry_cta | Try payment again |
| link_pending | Finish payment in the new tab. This window updates when your credit arrives. |
| credit_delayed | Payment received. Your credit will appear in a moment. |
| toast_ready | HUF Wallet ready · {credit} credit |
| toast_topup | Added {credit} credit |
| topup_title | Add credit |
| topup_sub | One top-up works across every model. |
| topup_cta | Continue to payment |
| balance_label | HUF Wallet balance |
| recharge / receipts / active | Recharge / Receipts / Active |
| spend_month | Spend this month |
| spend_of | of {added} added · {agents} agents |
| models_included / models_meta | Models included / {n} models · all billed from your wallet |
| recent_usage / last_7_days | Recent usage by agent / Last 7 days |
| manage_wallet | Manage wallet & receipts |
| own_keys_title | Own API keys |
| own_keys_heading | Your own API keys |
| own_keys_sub | Bring your own account and bill with each provider. Fully supported. |
| own_keys_callout | Rather not manage keys? One HUF Wallet covers all these models. |
| own_keys_try | Try it |
| model_ready / via_wallet / change_model | Ready / via HUF Wallet · default / Change model |
| model_source / model | Model source / Model |
| picker_group_wallet / picker_default / picker_left | HUF Wallet / Default / {balance} left |
| picker_group_byok | Your own API keys |
| picker_models_count | {n} models |
| picker_add_key_prompt / picker_add_key | Need another provider? / Add your own key |
| choose_model_hint | Choose a model to create the agent |
| low_balance | Low balance |

Presets: `RECHARGE_PRESETS = [5, 10, 25]` plus Other (free input, min `MIN_RECHARGE_USD = 5`); `DEFAULT_RECHARGE_USD = 10`.

## 4. Build tasks (waves, disjoint file scopes)

Paths below are relative to the repo root unless they name `huf_gateway`. Each task commits only its own files with `Track-Item: <id>`, as Safwan Erooth <esafwan@gmail.com>, no attribution.

| Wave | ID | Task | File scope |
|---|---|---|---|
| 1 | T01 | Gateway key-authed order endpoint | `huf_gateway/internal/account/*`, `huf_gateway/internal/payments/order.go`, `huf_gateway/internal/payments/*_test.go`, `huf_gateway/cmd/gateway/main.go`, `huf_gateway/cmd/gateway/main_test.go` (own worktree + branch) |
| 1 | T02 | HUF backend proxy | `huf/ai/huf_inference/api.py`, `client.py`, `tests/test_api.py`, `tests/test_client.py` |
| 1 | T03 | Copy, store, API client | `walletCopy.ts`, `walletStore.ts`, `services/hufInferenceApi.ts`, their tests |
| 1 | T04 | Razorpay loader | `frontend/src/lib/payments/razorpayCheckout.ts` + test |
| 1 | T05 | Provider logos | `ProviderLogos.tsx` + test |
| 2 | T06 | Checkout hook + dialog + amount picker | `useWalletCheckout.ts`, `WalletSetupDialog.tsx`, `RechargePresets.tsx`, tests |
| 2 | T07 | Header wallet chip | `WalletChip.tsx`, `layouts/UnifiedHeader.tsx`, tests |
| 3 | T08 | Promo / empty card | `WalletPromoCard.tsx` + test |
| 3 | T09 | AI page + route | `pages/AiWalletPage.tsx`, `components/hufInference/wallet/*`, `App.tsx`, tests |
| 3 | T10 | Recharge surfaces | `BalanceWidget.tsx`, `RechargeButton.tsx`, `rechargeAction.ts`, `components/chat/ChatErrorCard.tsx`, `ChatErrorCard.recharge.test.tsx`, `__tests__/Usage.test.tsx` |
| 3 | T11 | Sidebar + titles | `components/app-sidebar.tsx`, `layouts/pageTitle.ts`, sidebar tests |
| 3 | T12 | Own keys page | `pages/AiProvidersPage.tsx`, `components/settings/ProviderModelTabs.tsx`, `pages/AiProvidersPage*.test.tsx` |
| 4 | T13 | Agent create flow | `components/agent/create/AgentCreateCard.tsx` + test, `pages/AgentFormPage.tsx` |
| 4 | T14 | Model source picker | `components/agent/tabs/SetupTab.tsx` + test, `components/ui/combobox.tsx` + test |
| 4 | T15 | Hub and Home empty states | `pages/HubSimplePage.tsx`, `pages/HomePage.tsx`, their tests |
| 5 | T16 | Integration, cleanup, browser proof | deletes `ConnectWizard.tsx`, `ConnectCard.tsx`, `__tests__/ConnectWizard.test.tsx`; `components/agent/try/AgentTryPanel.tsx` (link copy); `docs/huf-inference/*` |

Acceptance for every frontend task: `npm run typecheck` and the task's vitest files pass in `frontend/`; T09 and T16 also run `npm run build`. Backend: `bench --site hinfui.localhost run-tests --app huf --module huf.ai.huf_inference.tests.test_api` on bench `hinfui`. Gateway: `go test ./internal/account/... ./internal/payments/... ./cmd/gateway/...`.

## 5. Open questions for the owner

- Q1 Fee and GST copy: 10% credit fee is shown ("You will receive $10.00 in credit, with "Credit $10.00 + processing fee $0.80 = $10.80" shown below it"); the hosted page also says 18% GST is added. Decide the final wording; only `CREDIT_FEE_RATE` and `gst_note` change.
- Q2 Receipts: v1 lists payments in a dialog; invoice download needs a signed invoice URL from the gateway (later).
