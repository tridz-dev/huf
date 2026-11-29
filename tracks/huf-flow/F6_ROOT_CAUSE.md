# F6: typed STOP / START / CHECK_BALANCE got no bot reply

(Append to WA_LIVE_TRACKER.md on the huf-flow track; kept as its own file here because that tracker is not on pre-develop.)

## Evidence (relay log, read-only, /home/ubuntu/wa-relay/logs/inbound.jsonl, phones masked)
- 48 of 50 signed callbacks are `statuses` only (sent/delivered/read) plus 2 template-status updates.
- Two callbacks did carry `messages`: text "Hi" (2026-11-29T00:00:12Z) and "START" (00:05:21Z). So the app-level `messages` subscription works and reached the relay.
- No callback for typed STOP or CHECK_BALANCE exists in the log. Those never reached the relay.

## Cause A: Meta / config (owner action, documented only, no Meta settings changed)
For STOP and CHECK_BALANCE nothing arrived, so Huf was never called. Check in Meta: the phone number `webhook_configuration` override (a number-level override beats the app subscription; the old staging override was cleared once, verify it did not return) and that the app `messages` field stays subscribed. Also the test recipient must have an open 24h session to type free text.

## Cause B: Huf code (fixed here)
`_handle_consent_event` ignored a consent keyword from a sender with no access entry ("Sender is not admitted; consent keyword ignored") unless a template was sent first. On a gateway with direct policy `Open` strangers ARE admitted, so a STOP was dropped (no opt-out record, no reply) and later messages still ran agents. Fix: on `Open` gateways an unknown sender's STOP is recorded and answered. Allow list / Pairing behaviour is unchanged (stranger's STOP stays silent).

## CHECK_BALANCE
Not a Huf keyword. With no matching binding or default target, routing returns `Unrouted` with reason "No enabled route matches this message" (the "Rejected, no binding" event). That is correct: bind a route for it on the gateway. Test asserts it is not treated as consent.

Tests: huf/ai/gateway_adapters/tests/test_gateway_consent_keywords_wa.py (the Open-gateway STOP test failed on base, passes now).
