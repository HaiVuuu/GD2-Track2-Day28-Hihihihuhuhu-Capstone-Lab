#!/bin/bash
# Tự kiểm CP2/CP3 mặt phẳng dữ liệu (chạy từ máy host, cần .env và hệ đang chạy). Thoát != 0 nếu có assert rớt.
# Dùng: bash scripts/verify-data.sh | tee evidence/cp3-data.txt
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
P=${PIPELINE_URL:-http://127.0.0.1:28116}
# không phụ thuộc jq: j <đường.dẫn> đọc JSON từ stdin (khóa chứa "/" dùng dấu | để ngăn cấp: 'bronze/cdc|rows')
j() { python3 -c "import sys,json;d=json.load(sys.stdin)
for k in sys.argv[1].split('|'): d=d[int(k)] if k.isdigit() else d[k]
print(d)" "$1" 2>/dev/null || python -c "import sys,json;d=json.load(sys.stdin)
for k in sys.argv[1].split('|'): d=d[int(k)] if k.isdigit() else d[k]
print(d)" "$1"; }
PSQL="docker exec -i vin-day28-postgres-1 psql -U postgres -d capstone -Atq"
FAIL=0
ok()   { echo "  [OK]   $*"; }
bad()  { echo "  [FAIL] $*"; FAIL=1; }
call() { curl -s -m 180 -o /tmp/vd.out -w '%{http_code}' -X POST "$P/steps/$1" -H "Authorization: Bearer $PIPELINE_TOKEN" -H 'content-type: application/json' -d '{"airflow_run_id":"verify"}'; }
chain() { for s in bronze silver contract gold publish; do c=$(call $s); [ "$s" = bronze ] && [ "$(j changed </tmp/vd.out 2>/dev/null | tr A-Z a-z)" = false ] && { echo "$s=skip"; return 0; }; echo -n "$s=$c "; [ "$c" = 200 ] || { echo; return 1; }; done; echo; }
api()   { curl -s "$P$1" -H "Authorization: Bearer $PIPELINE_TOKEN"; }
wait_events() { sleep 6; }   # CDC -> Kafka trong vài giây
gv()    { api /publication | j gold_version; }

echo "== CP2: Debezium + 3 topic"
ST=$(curl -s localhost:28115/connectors/day28-postgres/status); echo "connector=$(echo "$ST" | j connector\|state) task=$(echo "$ST" | j tasks\|0\|state)"
for t in vin.crm.accounts vin.erp.orders vin.erp.credit_requests; do
  n=$(MSYS_NO_PATHCONV=1 docker exec vin-day28-kafka-1 /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic $t 2>/dev/null | awk -F: '{s+=$3} END{print s+0}')
  echo "  topic $t offsets=$n"
done

ACC=$($PSQL -c "select a.id from crm.accounts a where a.segment='mid' and a.status='active' order by id limit 1")
V0=$(gv); BEFORE=$(api /facts/$ACC | j credit_vnd)
echo "== CP3.1 sửa nguồn -> gold_version tăng ($ACC credit $BEFORE, gold v$V0)"
$PSQL -c "update crm.accounts set credit_vnd=1500000000, updated_at=now() where id='$ACC'" >/dev/null
wait_events; chain
V1=$(gv); AFTER=$(api /facts/$ACC | j credit_vnd)
[ "$V1" -gt "$V0" ] && [ "$AFTER" = 1500000000 ] && ok "gold v$V0 -> v$V1, credit $BEFORE -> $AFTER" || bad "gold chưa đổi (v$V0 -> v$V1, credit=$AFTER)"
SV=$($PSQL -c "select credit_vnd||'/'||gold_version from serving.account_features where account_id='$ACC'")
[ "$SV" = "1500000000/$V1" ] && ok "serving.account_features khớp Gold ($SV)" || bad "serving lệch: $SV"

echo "== CP3.2 vượt trần phân khúc -> contract 422, Gold giữ nguyên, có quarantine"
$PSQL -c "update crm.accounts set credit_vnd=9000000000, updated_at=now() where id='$ACC'" >/dev/null   # mid: trần 2 tỷ
wait_events
for s in bronze silver; do call $s >/dev/null; done
C=$(call contract); echo "  contract -> HTTP $C: $(head -c 220 /tmp/vd.out)"
[ "$C" = 422 ] && ok "contract trả 422" || bad "contract không chặn (HTTP $C)"
[ "$(gv)" = "$V1" ] && ok "Gold giữ nguyên v$V1" || bad "Gold đã đổi khi vi phạm"
Q=$(api /tables | j 'quarantine/contract|rows'); [ "$Q" -ge 1 ] && ok "quarantine/contract có $Q dòng" || bad "không có quarantine"
echo "  sửa lại nguồn..."
$PSQL -c "update crm.accounts set credit_vnd=1800000000, updated_at=now() where id='$ACC'" >/dev/null
wait_events; chain
V2=$(gv); [ "$V2" -gt "$V1" ] && [ "$(api /facts/$ACC | j credit_vnd)" = 1800000000 ] && ok "công bố lại Gold v$V2 sau khi sửa" || bad "không công bố lại"

echo "== CP3.3 xóa khách -> biến mất khỏi Gold"
DEL=$($PSQL -c "select a.id from crm.accounts a where not exists(select 1 from erp.orders o where o.account_id=a.id) and not exists(select 1 from erp.credit_requests r where r.account_id=a.id) order by id limit 1")
if [ -z "$DEL" ]; then
  DEL=$($PSQL -c "insert into crm.accounts(id,display_name,region,segment,status,credit_vnd) values('C-9999','Công ty thử xóa','Hà Nội','sme','active',100000000) returning id" | head -1)
  wait_events; chain >/dev/null
fi
[ "$(curl -s -o /dev/null -w '%{http_code}' $P/facts/$DEL -H "Authorization: Bearer $PIPELINE_TOKEN")" = 200 ] && echo "  $DEL có trong Gold trước khi xóa"
$PSQL -c "delete from crm.accounts where id='$DEL'" >/dev/null
wait_events; chain
[ "$(curl -s -o /dev/null -w '%{http_code}' $P/facts/$DEL -H "Authorization: Bearer $PIPELINE_TOKEN")" = 404 ] && ok "$DEL đã biến mất khỏi Gold" || bad "$DEL vẫn còn trong Gold"
[ "$($PSQL -c "select count(*) from serving.account_features where account_id='$DEL'")" = 0 ] && ok "và khỏi serving.account_features" || bad "serving còn $DEL"

echo "== CP3.4 replay bronze 2 lần -> số dòng không đổi"
R1=$(api /tables | j 'bronze/cdc|rows'); call bronze >/dev/null; call bronze >/dev/null; R2=$(api /tables | j 'bronze/cdc|rows')
[ "$R1" = "$R2" ] && ok "bronze/cdc $R1 = $R2 dòng" || bad "bronze đổi $R1 -> $R2"
V3=$(gv); chain >/dev/null; [ "$(gv)" = "$V3" ] && ok "chạy lại chuỗi không làm Gold đổi (v$V3)" || bad "Gold đổi khi replay"

echo "== Đối chiếu độc lập Gold vs SQL trực tiếp trên nguồn (confirmed+paid)"
SQLV=$($PSQL -c "select coalesce(sum(amount_vnd),0)||'/'||count(*) from erp.orders where account_id='$ACC' and status in ('confirmed','paid')")
GV=$(F=$(api /facts/$ACC); echo "$(echo "$F" | j confirmed_total_vnd)/$(echo "$F" | j confirmed_orders)")
[ "$SQLV" = "$GV" ] && ok "confirmed_total/orders $ACC: SQL=$SQLV Gold=$GV" || bad "lệch: SQL=$SQLV Gold=$GV"

echo "== Hoàn nguyên dữ liệu thử ($ACC credit -> $BEFORE)"
$PSQL -c "update crm.accounts set credit_vnd=$BEFORE, updated_at=now() where id='$ACC'" >/dev/null; wait_events; chain >/dev/null

echo; [ $FAIL = 0 ] && echo "KẾT QUẢ: ĐẠT" || echo "KẾT QUẢ: CÓ LỖI"; exit $FAIL
