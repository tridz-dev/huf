# Known incomplete features

This file tracks only gaps that have been checked against the current source. Each entry should
name the affected behavior and the date/source of its last verification; remove it when resolved.

## Retired status note: Gateways UI

The 2026-08 note that Gateway navigation and the Flow trigger were disabled is stale. The current
branch mounts `/gateways` in `frontend/src/App.tsx`, includes the Gateway page and provider setup
panels, and has gateway ingress and Flow trigger code. Check the provider-specific runbook and
current tests for readiness; this file does not record an active Gateway blocker.
