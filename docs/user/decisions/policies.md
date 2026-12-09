# Policies

A policy is a short list of questions for one decision. Each question has a
kind:

- **Select**: pick one option from a list you define.
- **Judge**: answer yes or no against written criteria.
- **Score**: give a number on a scale.

## Write a policy

1. Open **Decisions > Policies > New**.
2. Name the policy and pick its purpose from the list (for example Generic or Flow Routing).
3. Add questions. For a select question, add the options and a short
   description for each. For a judge question, write the positive and negative
   criteria. Vague criteria give vague answers.
4. Add state bindings. Only the fields you bind are sent to the model. Leave
   out anything you do not need.
5. Validate. Fix anything marked invalid.
6. Publish. Publishing creates a new version. The old version stays available.

A demo policy, `demo-route-ticket`, is seeded as a Draft. Copy it to try the
flow.

![The policies list](img/policies-list.png)

## Versions

The versions page lists each version with its date, author and checksum.

- **Diff** two versions to see what changed.
- **Pin** a version to make a flow or binding use it.
- **Roll back** by setting an older version as active.

Pinning and rollback need the admin permission. Authors can view and diff.

## Replay

Replay runs a policy over past calls, or over a state you paste, using a chosen
deployment. Use it before you publish a change. Replay does not act on
anything. It only shows what the policy would have answered.

## API access

A policy is hidden from the REST API until its **Allow API access** toggle is
on. Turning it on needs the admin permission. The toggle does not grant
anyone access by itself. The API key still needs its scope.

## Limits

Keep a policy to a few questions. Each question adds cost and latency. The
policy's state size limit rejects oversize state before any call is made.

## Unverified

- Default state size and confidence thresholds shown in the editor come from
  the policy schema and may change.
