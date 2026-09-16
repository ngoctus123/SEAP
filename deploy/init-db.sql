-- ==============================================================================
-- SEAP Local Development / CI Database Initialization Script
-- Mounted to /docker-entrypoint-initdb.d/init-db.sql in PostgreSQL container
-- ==============================================================================

-- 1. Create Test Database for isolated integration tests
SELECT 'CREATE DATABASE seap_test'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'seap_test')\gexec

-- 2. Create Roles and Runtime Application User
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'seap_app_role') THEN
        CREATE ROLE seap_app_role;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'seap_audit_reader_role') THEN
        CREATE ROLE seap_audit_reader_role;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'seap_app_user') THEN
        CREATE USER seap_app_user WITH PASSWORD 'seap_app_dev_password_only';
    END IF;
    GRANT seap_app_role TO seap_app_user;
END
$$;

-- 3. Grant Connection Privileges
GRANT CONNECT ON DATABASE seap TO seap_app_role;
GRANT CONNECT ON DATABASE seap TO seap_app_user;
GRANT CONNECT ON DATABASE seap_test TO seap_app_role;
GRANT CONNECT ON DATABASE seap_test TO seap_app_user;
