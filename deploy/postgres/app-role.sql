-- Creates the restricted role the application connects as.
--
-- PostgreSQL superusers ignore row-level security, so connecting as the
-- database superuser silently disables tenant isolation. This script is safe to
-- run repeatedly and also converts databases created before the role existed.
--
-- Run as a superuser, connected to the application database:
--   psql -d scm -v app_password=SECRET -f app-role.sql
\set ON_ERROR_STOP on

SELECT 'CREATE ROLE scm_app'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'scm_app') \gexec

ALTER ROLE scm_app WITH LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD :'app_password';

ALTER DATABASE :"DBNAME" OWNER TO scm_app;
ALTER SCHEMA public OWNER TO scm_app;

-- Migrations need ownership. Sequences owned by a column follow their table.
SELECT format('ALTER TABLE %I.%I OWNER TO scm_app', n.nspname, c.relname)
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND pg_get_userbyid(c.relowner) <> 'scm_app'
  AND (
      c.relkind IN ('r', 'p', 'v', 'm')
      OR (c.relkind = 'S' AND NOT EXISTS (
          SELECT 1 FROM pg_depend d
          WHERE d.classid = 'pg_class'::regclass
            AND d.objid = c.oid AND d.deptype IN ('a', 'i')
      ))
  ) \gexec
