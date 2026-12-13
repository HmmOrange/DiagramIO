-- psql chạy bằng quản trị viên trên cả volume mới và volume đã có V1–V4.
\getenv migrator_password MIGRATOR_DB_PASSWORD
\getenv app_password APP_DB_PASSWORD
\getenv admin_password PGPASSWORD

DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles
               WHERE rolname IN ('diagramio_migrator', 'diagramio_app')
                 AND (rolsuper OR rolcreaterole OR rolcreatedb)) THEN
        RAISE EXCEPTION 'DiagramIO roles must be separate from administrator roles';
    END IF;
END $$;

SELECT :'migrator_password' = :'app_password'
    OR :'admin_password' IN (:'migrator_password', :'app_password') AS reused_password \gset
\if :reused_password
    DO $$ BEGIN RAISE EXCEPTION 'Use separate passwords for admin, migrator and app'; END $$;
\endif

SELECT 'CREATE ROLE diagramio_migrator LOGIN PASSWORD ' || quote_literal(:'migrator_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'diagramio_migrator') \gexec
SELECT 'CREATE ROLE diagramio_app LOGIN PASSWORD ' || quote_literal(:'app_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'diagramio_app') \gexec

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO diagramio_migrator;
GRANT USAGE ON SCHEMA public TO diagramio_app;

-- Bản Compose trước dùng tài khoản quản trị để chạy Flyway.
SELECT format('ALTER TABLE public.%I OWNER TO diagramio_migrator', tablename)
FROM pg_tables
WHERE schemaname = 'public' AND tableowner = current_user
  AND tablename IN ('flyway_schema_history', 'users', 'refresh_tokens',
                    'diagrams', 'diagram_shares', 'diagram_versions') \gexec
