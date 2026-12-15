#!/usr/bin/env bash
set -euo pipefail
if [ "$1" = webserver ]; then
  airflow db migrate
  # Idempotent user creation without masking migration errors.
  if ! airflow users list --output json | python -c 'import json,sys; sys.exit(0 if any(x["username"]=="admin" for x in json.load(sys.stdin)) else 1)'; then
    airflow users create --username admin --firstname Day28 --lastname Admin --role Admin --email admin@day28.local --password "$AIRFLOW_ADMIN_PASSWORD" >/dev/null
  fi
else
  until airflow db check-migrations --migration-wait-timeout 10; do sleep 3; done
fi
exec airflow "$1"
