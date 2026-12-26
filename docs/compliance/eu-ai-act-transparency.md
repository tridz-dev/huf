# EU AI Act: transparency and deployer obligations

> **Readiness self-assessment, not a certification or audit report. Dated 2026-12-26.**

This is not legal advice. Reference: Regulation (EU) 2024/1689. Article 50 transparency obligations and most high-risk obligations apply from 2 August 2026; check current Commission guidance and any amendments for dates that apply to you.

## Huf's position

Huf is general-purpose software for building AI agents on top of third-party models. Huf does not train or place on the market a general-purpose AI model, so the GPAI model obligations (Art. 53–55) sit with model providers (for example OpenAI, Anthropic, Google). An organization that configures Huf into a system for a specific purpose and puts it into service under its name may be the **provider** of that AI system; an organization using it under its authority is the **deployer**. Self-hosters are usually both.

## Article 50 transparency

| Obligation | Who | What Huf provides | Gap / deployer action |
|---|---|---|---|
| 50(1) Tell people they are interacting with an AI system, unless obvious | Provider of the system | Agent instructions can state it; Telegram Business replies support a `business_disclosure` footer (huf/ai/gateway_adapters/telegram_business_agent.py); channel consent records (channel_consent/, gateway_consent/) | No platform-wide default disclosure on web chat, WhatsApp, voice or other channels. Deployer must add disclosure text per channel |
| 50(2) Mark synthetic audio, image, video and text as AI-generated in machine-readable form | Provider of the system generating content | Generated media is stored with model metadata (agent_message fields generated_image, generated_audio, generated_video, model, provider) | No C2PA or watermark embedding. Rely on model provider marking or add it |
| 50(3) Inform people exposed to emotion recognition or biometric categorisation | Deployer | Huf ships no such feature | Do not add without assessment |
| 50(4) Disclose deepfakes and AI-generated text published on matters of public interest | Deployer | Voice and image generation through providers (elevenlabs_settings/, huf/ai/voice/) | Label published content; human editorial review exempts text |

## High-risk uses (Annex III)

Huf is not designed or assessed for Annex III uses (employment screening, credit scoring, essential services eligibility, education assessment, law enforcement, migration, justice, biometric identification, critical infrastructure). A deployer that builds such a system takes on provider or deployer obligations, including risk management (Art. 9), data governance (Art. 10), logging (Art. 12), human oversight (Art. 14), accuracy and robustness (Art. 15), fundamental rights impact assessment for some deployers (Art. 27), and registration.

| Requirement | Huf feature that can support it | Not provided |
|---|---|---|
| Logging (Art. 12, 19, 26(6)) | Agent Run, Agent Tool Call, Agent Message, trace spans, config and prompt snapshots (agent_config_snapshot/, agent_run_prompt_snapshot/) | Tamper-evident log storage; retention of at least six months must be configured by the deployer |
| Human oversight (Art. 14) | Tool confirmation, execution approvals, human handoff, run stop | Oversight design and staff training |
| Accuracy, robustness (Art. 15) | Evaluation datasets, gates and schedules | Validated accuracy metrics for the specific use |
| Risk management (Art. 9) | risk-register.md as a starting point | Use-specific risk process |
| Technical documentation (Art. 11, Annex IV) | docs/architecture/; agent config snapshots | Use-specific documentation |

## Prohibited practices (Art. 5)

Deployers must not use Huf for prohibited practices (manipulative techniques causing harm, social scoring, untargeted facial image scraping, workplace or school emotion inference, and others). Huf has no technical block for these; this is a usage obligation.

## AI literacy (Art. 4)

Applies to providers and deployers since 2 February 2025: staff operating Huf agents need adequate AI literacy. Operator responsibility.
