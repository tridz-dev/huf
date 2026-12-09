# QA freshness

Re-test only what changed since a feature's last proven e2e run.

- `feature_registry.yaml`: features, `depends_on` globs, `uses` (shared edges), `last_e2e {commit, date, run, evidence, providers}`, `recipe`, `cost` (S/M/L). `last_e2e: null` means never tested. Evidence paths are relative to the QA report folder (`agent-settings-qa`), outside this repo.
- `python3 qa/qa_dirty.py [--head REF] [--json] [--allow-uncovered]`: diffs `last_e2e.commit..HEAD` (with rename detection) and prints a class per feature: `clean`, `smoke` (shared edge or pure rename), `dirty` (own files changed, deletions count), `full-rerun` (`global_dirty` file changed), `never-tested` (null or unreachable base). Docs, tests and `ignore` globs never dirty anything. A dirty child dirties its parent; a dirty parent makes children at least smoke (children inherit `uses`, not `depends_on`). Changed files that no feature or shared edge owns are listed as UNCOVERED and fail the run (exit 2). Exit 1 means work is needed, 0 means all clean.
- `python3 qa/qa_mark.py FEATURE... --commit SHA --run RUN --evidence PATH --providers g,a,o`: records a run, only if the evidence path exists and is non-empty and the commit is an ancestor of HEAD. It rewrites the YAML, which drops comments and anchors, so review the diff.
- Tests: `python3 -m unittest qa.test_qa_dirty`.

Limits: the registry is bootstrapped from the agent-settings QA reports and covers only the areas tested there; many other areas (flows, evals, graph, external, api/v1) are not mapped yet and show as UNCOVERED. A `patches.txt` change is a global trigger (no demotion for unrelated patches yet). Entries with `attested_by` have no evidence.
