#!/usr/bin/env bash
# Database bootstrap only. Hung adds 10-data.sql/sh with schemas, grants, publication and seed.
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v cdc="$CDC_PASSWORD" -v ingest="$INGEST_DB_PASSWORD" -v app="$APP_DB_PASSWORD" \
  -v airflow="$AIRFLOW_DB_PASSWORD" -v litellm="$LITELLM_DB_PASSWORD" \
  -v langfuse="$LANGFUSE_DB_PASSWORD" -v agent="$AGENT_DB_PASSWORD" <<'SQL'
CREATE ROLE cdc LOGIN REPLICATION PASSWORD :'cdc';
CREATE ROLE ingest LOGIN PASSWORD :'ingest';
CREATE ROLE agent_app LOGIN PASSWORD :'app';
CREATE ROLE airflow LOGIN PASSWORD :'airflow';
CREATE ROLE litellm LOGIN PASSWORD :'litellm';
CREATE ROLE langfuse LOGIN PASSWORD :'langfuse';
CREATE ROLE agent_state LOGIN PASSWORD :'agent';
CREATE DATABASE capstone;
CREATE DATABASE airflow OWNER airflow;
CREATE DATABASE litellm OWNER litellm;
CREATE DATABASE langfuse OWNER langfuse;
CREATE DATABASE agent OWNER agent_state;
REVOKE CONNECT ON DATABASE capstone FROM PUBLIC;
GRANT CONNECT ON DATABASE capstone TO cdc, ingest, agent_app;
SQL
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname capstone -c 'CREATE EXTENSION IF NOT EXISTS vector;'
