-- ExpensIQ database bootstrap.
--
-- Runs once, at first initialisation of the PostgreSQL data volume
-- (/docker-entrypoint-initdb.d). It is NOT an Alembic migration and it does not
-- create business tables.
--
-- Ownership boundaries (docs/ERD.md §5):
--   expensiq : all ExpensIQ business data. Tables are managed by Alembic.
--   adk      : ADK session persistence. Tables are created by ADK's
--              DatabaseSessionService inside the agent-worker. Never ALTERed
--              or duplicated by ExpensIQ migrations.

CREATE SCHEMA IF NOT EXISTS expensiq;
CREATE SCHEMA IF NOT EXISTS adk;

COMMENT ON SCHEMA expensiq IS
  'ExpensIQ business data. Schema and tables managed by Alembic (backend/alembic).';
COMMENT ON SCHEMA adk IS
  'ADK agent session state (sessions/events/app_states/user_states). Tables are created by ADK DatabaseSessionService in the agent-worker; not managed by Alembic.';

-- Explicit privileges for the application role. The init script runs as the
-- superuser role named by POSTGRES_USER, which also owns these schemas.
GRANT USAGE, CREATE ON SCHEMA expensiq TO CURRENT_USER;
-- The worker role needs CREATE on `adk` to let DatabaseSessionService create its
-- own tables on first run. ExpensIQ Alembic never manages these tables.
GRANT USAGE, CREATE ON SCHEMA adk TO CURRENT_USER;
