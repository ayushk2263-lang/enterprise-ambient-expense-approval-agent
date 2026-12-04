# Phase 12 — Backup and Recovery

## PostgreSQL

### Backup

```bash
pg_dump -Fc -f expensiq.dump "$DATABASE_URL"
```

### Restore

```bash
pg_restore -d "$TARGET_DATABASE_URL" expensiq.dump
```

### Verification performed

A full backup (`pg_dump -Fc`) and restore (`pg_restore`) were executed against
embedded PostgreSQL in this environment, including the full Alembic migration
chain (through `0005_finance_intelligence`). Both `expensiq.expense_risk_flags`
and `expensiq.policy_versions` were present after restore. Procedure: verified.
Data-content verification beyond table existence: not performed in this run.

## Retention

Recommended: daily full backups, 30-day retention, off-site encrypted storage.
Encryption at rest for backups is a deployment responsibility.

## Migration recovery

Alembic owns only the `expensiq` schema. On failure, restore from the last
backup and re-run `alembic upgrade head`. The `adk` schema is owned by ADK's
`DatabaseSessionService` and must be backed up separately.

## Receipt storage

`UPLOAD_STORAGE_BACKEND=local` stores files on disk (`UPLOAD_LOCAL_DIR`); back up
that directory alongside the database. For `gcs`, rely on bucket versioning.

## Worker / Redis / ClamAV recovery

- Worker restarts re-queue in-flight runs; pending expenses remain in
  `submitted`/`processing` for the background processor.
- Redis is ephemeral (limiter state); loss only resets rate-limit windows.
- ClamAV restart reloads signatures from the persistent `clamdb` volume.
PY