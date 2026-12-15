#!/usr/bin/env bash
set -euo pipefail
# PUT updates an existing connector; password never written to a repository file or log.
curl --fail --silent --show-error -X PUT http://connect:8083/connectors/day28-postgres/config \
  -H 'Content-Type: application/json' --data-binary @- >/dev/null <<JSON
{"connector.class":"io.debezium.connector.postgresql.PostgresConnector","database.hostname":"postgres","database.port":"5432","database.user":"cdc","database.password":"${CDC_PASSWORD}","database.dbname":"capstone","topic.prefix":"vin","plugin.name":"pgoutput","slot.name":"day28_slot","publication.name":"day28_publication","publication.autocreate.mode":"disabled","table.include.list":"crm.accounts,erp.orders,erp.credit_requests","snapshot.mode":"initial","tombstones.on.delete":"true","key.converter":"org.apache.kafka.connect.json.JsonConverter","key.converter.schemas.enable":"false","value.converter":"org.apache.kafka.connect.json.JsonConverter","value.converter.schemas.enable":"false","topic.creation.default.replication.factor":"1","topic.creation.default.partitions":"1"}
JSON
for attempt in $(seq 1 60); do
  status=$(curl --fail --silent http://connect:8083/connectors/day28-postgres/status || true)
  if [[ "$status" == *'"state":"FAILED"'* ]]; then echo 'CDC task FAILED; inspect Connect with secrets redacted' >&2; exit 1; fi
  if [[ "$status" == *'"tasks":[{'* && "$status" != *'"state":"UNASSIGNED"'* && "$status" == *'"state":"RUNNING"'* ]]; then echo 'CDC connector and task RUNNING'; exit 0; fi
  sleep 2
done
echo 'CDC connector task readiness timed out' >&2
exit 1
