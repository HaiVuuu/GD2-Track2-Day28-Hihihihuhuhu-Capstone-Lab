#!/usr/bin/env bash
# Data schema/seed from Hung, after the platform's database/role bootstrap.
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname capstone --file /opt/day28/schema.sql
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname capstone --file /opt/day28/seed.sql
