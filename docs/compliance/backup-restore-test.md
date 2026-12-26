# Backup and restore test

> **Readiness self-assessment, not a certification or audit report. Dated 2026-12-26.**

Template for operators. Results below are intentionally empty: fill them in from real tests. Do not record a test as passed without evidence.

## Procedure (version 2026-12-26)

1. **Plan.** Record the date, the site, the backup to restore (timestamp), the tester and the target RPO/RTO.
2. **Back up.** On production: `bench --site <site> backup --with-files`. Confirm the database, public files, private files and `site_config.json` backups exist and were copied off-host. Store the encryption key from site_config.json separately and securely; without it, encrypted Password fields (provider keys) cannot be decrypted.
3. **Prepare an isolated target.** A separate bench with the same Frappe and Huf versions, no outbound network to production channels (disable gateway webhooks and schedulers: `bench --site <restore-site> set-config pause_scheduler 1`).
4. **Restore.** `bench --site <restore-site> restore <db.sql.gz> --with-public-files <public.tar> --with-private-files <private.tar>`, then copy the `encryption_key`, then `bench --site <restore-site> migrate`.
5. **Verify.**
   - Log in as an admin; open an Agent and a recent Agent Conversation and check message count against production at backup time.
   - Open an AI Provider and confirm the key decrypts (use "test connection", or `get_password` in console), without sending production traffic.
   - Open a knowledge source and run a retrieval; open an uploaded private file.
   - Check row counts for Agent Run, Agent Message, Knowledge Input against production at backup time.
6. **Measure.** Time from start of restore to verified site (RTO actual); age of the backup used (RPO actual).
7. **Clean up.** Destroy the restore site and its copy of data, or keep it under the same access controls as production.
8. **Record** the results below and file follow-up tickets for failures.

## Results

| Date | Tester | Backup timestamp | Site / version | RPO target / actual | RTO target / actual | Checks passed | Issues / tickets | Approved by |
|---|---|---|---|---|---|---|---|---|
| | | | | | | | | |
