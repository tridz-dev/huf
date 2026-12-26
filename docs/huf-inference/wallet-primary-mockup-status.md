# Wallet primary mockups: status

## Mockup status and overrides (read before building from a mockup)

Spec: `docs/huf-inference/wallet-primary-build.md` wins wherever a mockup disagrees.

| Mockup | Status | Override |
| --- | --- | --- |
| 03-setup-code | RETIRED | Drew 3 steps, a "Verify and continue" button and "Next: add credit, from $5". D2/D3 say 2 steps (Account, Payment), auto-verify on the 6th digit, and "After you confirm, payment opens for {amount}". Do not copy the 3-segment bar or the extra button. |
| 06b, 06d, 06e | CONTENT ONLY | Position overridden by D1: the setup is a centered Dialog (`DialogScrollContent`), not a right-side Sheet. Razorpay (06e) opens over that centered dialog. Drop the "Agent saved" chip (D3). |
| 06, 06b | COPY OVERRIDDEN | Use `promo_title` "One wallet for every model" and `promo_cta` "Start with {amount} credit" (not "Pick a brain for your agent" / "Continue with HUF Wallet"). Use `receive_credit` "You will receive {credit} in credit". |
| 03 / 06d | COPY OVERRIDDEN | Use `code_title` "Check your email" plus `code_expiry` "The code expires in 10 minutes." |
| 01, 01-mobile, 04 | LOGOS OVERRIDDEN | Letter tiles (O/A/D/G/K) are placeholders. Use `ProviderLogos` (D7) everywhere: `aria-hidden` next to visible names, `aria-label` only where a logo stands alone (06c model row). |
| 04 | CALLOUT | The "Rather not manage keys?" callout opens the setup dialog in `setup` mode; it is not a navigation. The "Advanced: use your own API key" disclosure is removed. |
| 06, 06b | OWN-KEY LINK | "Use your own API key" is a real underlined link, at least 4.5:1 contrast, opening `/providers?starter=` in a new tab so the agent draft is kept. |
