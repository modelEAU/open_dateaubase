-- PostgreSQL counterpart of init.sql, run with psql against an empty open_dateaubase database.

\set ON_ERROR_STOP on

-- Full schema, generated from schema_dictionary/tables/*.yaml
\i /sql_generation_scripts/v2.12.0_create_postgres.sql

-- Vocabulary seed, generated from the YAML seed_data fields
\i /sql_generation_scripts/v2.12.0_seed_postgres.sql

-- Row-level security last, once the seed has landed
\i /sql_generation_scripts/v2.12.0_security_postgres.sql

SELECT "Version", "AppliedDateTime", "Description" FROM dbo."SchemaVersion" ORDER BY "AppliedDateTime";
