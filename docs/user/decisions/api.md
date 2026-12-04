# API

Other systems can call published policies through REST v1. See
[the API reference](../../../api-docs/decisions/README.md) for routes and
schemas.

## Before you start

1. Turn on API access for the policy.
2. Create an API key with the decision scopes you need.
3. Make sure the key's user has the matching decision permission.

All three are required. A missing piece returns a clear error.

## Run a decision

Send a run request with the policy name, the state and, if needed, the
candidates. Add an `Idempotency-Key` header so a retry returns the stored
result instead of making a second call. Reusing a key with a different body
returns 409.

## Errors

Errors use the standard v1 envelope. Common codes:

- `decision_runtime_disabled` (503): the site kill switch is off.
- `policy_not_found` (404).
- 403 when API access is off for the policy.
- 429 when the rate limit for the key and policy is reached.

## Compatibility routes

Two compatibility routes accept OpenAI Decisions and System One request shapes.
They are off by default. An admin turns them on in Agent Settings. They are
ad-hoc calls, so they need the admin scope.

## Unverified

- Default rate limit (60 per minute) and the compatibility switch name come
  from the contract. Check Agent Settings on your site.
