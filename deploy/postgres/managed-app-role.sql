-- Restricted runtime role for managed PostgreSQL such as Neon, where the owner
-- role bypasses row-level security and no superuser is available.
--
-- The owner keeps the tables and runs migrations; the application connects as
-- scm_app. This only adds a role and grants, so it does not affect a running
-- application. It is safe to run repeatedly.
--
-- Run as the owner, connected to the application database:
--   psql "$OWNER_DATABASE_URL" -f managed-app-role.sql
-- Then set the role's password in the provider's console.
\set ON_ERROR_STOP on
BEGIN;

SELECT 'CREATE ROLE scm_app LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'scm_app') \gexec

GRANT USAGE ON SCHEMA public TO scm_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO scm_app;
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO scm_app;

-- Tables added by later migrations.
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO scm_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO scm_app;

COMMIT;
