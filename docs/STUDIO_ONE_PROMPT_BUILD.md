# One-prompt Studio build: expected behaviour

Root causes of the final benchmark arm B failure (8 rejections, no proposal), from the recorded tool results:

1. Not a missing data model. Book, Borrower and Loan existed. Every rejection came from the `issue_book` / `return_book` preset action contract.
2. Opaque preset rules: `issue_book` required exactly `book, borrower, issued_on, due_date`; the error said only "unsupported Loan fields" and never listed them. The model tried `[due_date]`, `[issued_on]`, `[issued_on, due_date]`, then `title`.
3. Missing `fields` on a preset or `create_doc` returned "Fields must be a non-empty list" with no hint that presets omit it while `create_doc` requires it.
4. Wrong preset `id`/`kind` (for example `issue_loan`) produced a generic "fixed lending action IDs" message.
5. `title` on Loan is read-only; the error did not list writable fields.
Arms C/C2 hit the same classes (3-4 rejections) and recovered by luck.

Design chosen: keep two approvals on a fresh site (native blueprint for data, then the Studio plan). The routing guidance already says so. A Studio `doctypes` section would duplicate the native blueprint validator and bypass its permission checks. Presets now normalize to their fixed field set (a partial, reordered or omitted list is accepted and replaced server side); unknown fields, ids and kinds fail with messages that name the fixed values. Generic actions list writable fields on error. The routing guidance states the preset contract up front.

Expected: with DocTypes present, one Studio proposal (first call should pass); on a fresh site, native blueprint approval, then Studio approval. Live model verification is pending (W43/W13c).
