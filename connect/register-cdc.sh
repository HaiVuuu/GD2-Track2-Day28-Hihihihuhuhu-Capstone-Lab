#!/bin/sh
# Đăng ký Debezium connector (idempotent: PUT config -> tạo mới hoặc cập nhật). Thoát 0 khi connector RUNNING.
set -eu
CONNECT_URL="${CONNECT_URL:-http://connect:8083}"
NAME=day28-postgres

until curl -sf "$CONNECT_URL/connectors" >/dev/null; do echo "chờ connect..."; sleep 3; done

curl -sf -X PUT "$CONNECT_URL/connectors/$NAME/config" -H 'Content-Type: application/json' -d @- >/dev/null <<JSON
{
  "connector.class": "io.debezium.connector.postgresql.PostgresConnector",
  "plugin.name": "pgoutput",
  "database.hostname": "postgres",
  "database.port": "5432",
  "database.user": "cdc",
  "database.password": "${CDC_PASSWORD}",
  "database.dbname": "capstone",
  "topic.prefix": "vin",
  "publication.name": "day28_publication",
  "publication.autocreate.mode": "disabled",
  "slot.name": "day28_slot",
  "table.include.list": "crm.accounts,erp.orders,erp.credit_requests",
  "snapshot.mode": "initial",
  "tombstones.on.delete": "true",
  "key.converter": "org.apache.kafka.connect.json.JsonConverter",
  "key.converter.schemas.enable": "false",
  "value.converter": "org.apache.kafka.connect.json.JsonConverter",
  "value.converter.schemas.enable": "false",
  "topic.creation.default.replication.factor": "1",
  "topic.creation.default.partitions": "1"
}
JSON
echo

for i in $(seq 1 30); do
  STATE=$(curl -sf "$CONNECT_URL/connectors/$NAME/status" | sed -n 's/.*"connector":{"state":"\([A-Z]*\)".*/\1/p')
  TASK=$(curl -sf "$CONNECT_URL/connectors/$NAME/status" | sed -n 's/.*"tasks":\[{[^]]*"state":"\([A-Z]*\)".*/\1/p')
  echo "connector=$STATE task=$TASK"
  [ "$STATE" = "RUNNING" ] && [ "$TASK" = "RUNNING" ] && exit 0
  sleep 3
done
echo "connector không lên RUNNING" >&2
exit 1
