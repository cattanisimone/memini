-- Executed once by the PostgreSQL image on an empty data volume.
\set ON_ERROR_STOP on
\getenv indexer_password INDEXER_PASSWORD
\getenv rest_password REST_PASSWORD
\getenv auth_password AUTH_DB_PASSWORD

CREATE ROLE brain_anon NOLOGIN;
CREATE ROLE brain_reader NOLOGIN;
CREATE ROLE authenticator LOGIN NOINHERIT PASSWORD :'rest_password';
GRANT brain_anon, brain_reader TO authenticator;
CREATE ROLE brain_indexer LOGIN PASSWORD :'indexer_password';
CREATE ROLE brain_auth LOGIN PASSWORD :'auth_password';
CREATE DATABASE keycloak OWNER brain_auth;
REVOKE ALL ON DATABASE keycloak FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO brain_indexer;
GRANT CREATE ON DATABASE brain TO brain_indexer;

CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;
GRANT USAGE ON SCHEMA extensions TO brain_indexer;
BEGIN;
SET LOCAL ROLE brain_indexer;
\i /brain/schema.sql
COMMIT;
