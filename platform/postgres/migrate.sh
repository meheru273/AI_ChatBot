#!/bin/sh
# Applies pending SQL migrations in filename order, then loads dev seed data.
#
# Each migration runs in its own transaction together with the row that
# records it, so a failed migration leaves no partial schema and no record.
# Connection settings come from the standard PG* environment variables.
set -eu
export PGOPTIONS='-c client_min_messages=warning'

psql_q(){ psql -X -q -v ON_ERROR_STOP=1 "$@"; }

# The role the application connects as. Not a superuser and not the table
# owner, so row-level security applies to it.
psql_q -v pw="$APP_DB_PASSWORD" <<'SQL'
SELECT 'CREATE ROLE app_user LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_user')\gexec
ALTER ROLE app_user PASSWORD :'pw';
SQL

# Airflow's metadata lives in its own database on the same server (profile:
# batch). Separate database, separate role: Airflow never touches app tables.
psql_q <<'SQL'
SELECT 'CREATE ROLE airflow LOGIN PASSWORD ''airflow_dev'''
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'airflow')\gexec
SELECT 'CREATE DATABASE airflow OWNER airflow'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'airflow')\gexec
SQL

psql_q -c "CREATE TABLE IF NOT EXISTS schema_migrations (
             version    text PRIMARY KEY,
             applied_at timestamptz NOT NULL DEFAULT now())"

for file in /platform/migrations/*.sql; do
  version=$(basename "$file")
  applied=$(psql -X -tAc "SELECT 1 FROM schema_migrations WHERE version = '$version'")
  if [ -z "$applied" ]; then
    echo "applying $version"
    psql_q --single-transaction -f "$file" \
      -c "INSERT INTO schema_migrations (version) VALUES ('$version')"
  fi
done

echo "loading dev seed"
psql_q -f /platform/seed.sql
echo "postgres ready"
