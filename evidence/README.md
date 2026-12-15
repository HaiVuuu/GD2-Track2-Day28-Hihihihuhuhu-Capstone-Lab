# Bằng chứng thật — 15/12/2026

## Kiểm tra local trên Compose chính

- `cp1-core.txt`: key/budget, Gemini qua alias llm, embedding 384, Postgres, metrics.
- `cp2-cp3-bootstrap.txt`: bootstrap lakehouse và 45 tài liệu/embedding.
- `cp2-cp3-local.txt`: CDC, contract/quarantine, recovery, delete, replay và đối chiếu SQL.
- `cp3-airflow-local.txt`: DAG failure chặn publish, nguồn phục hồi và DAG success.
- `cp3-search-local.txt`: truy hồi/rank và lọc vai trò.
- `cp4-cp5-live.txt`: MCP/JWT/RBAC, idempotency, A2A, sandbox runc/mạng bị chặn.
- `cp6-live.txt`: target/rule/panel/trace; `cp6-grafana.png`, `cp6-langfuse.png`: ảnh UI thật đã xem lại.
- `platform-runtime.txt`: docker ps/stats thật, snapshot không phải peak.
- `synthetic-data-proof.txt`: dữ liệu gửi provider là seed doanh nghiệp giả lập công khai.

## Kiểm tra nền

`platform-offline-tests.txt`: 14 test. `platform-static-checks.txt`: topology/secret. `platform-prometheus-config.txt`, `platform-promtool-rules.txt`, `platform-promtool-tests.txt`: scrape, 7 rule và scenario SLO. `integration-data-seed.txt`, `integration-postgres-data.txt`: seed determinism và DB riêng có schema/seed. `secret-history.txt`: scan lịch sử tại thời điểm chạy. `platform-model.txt`: revision/checksum. Các log preflight và smoke cũ được giữ để thấy lịch sử triển khai, không mô tả trạng thái cuối.

## Phân biệt diagnostic và nghiệm thu

`acceptance-20261215-183938-1.txt` và `acceptance-20261215-185846-1.txt` là lần chẩn đoán bị dừng sau lỗi; không có đủ 10 case. `acceptance-20261215-190607-1.txt` đạt 5/10, lỗi restart timeout60s kéo theo mất kết nối. `diagnostic-acceptance-*` chỉ chạy case được chọn, không thay cho 10/10. Chỉ log có summary10/10 và exit0 mới được tính; ba lần liên tiếp và CP7 sẽ được ghi rõ trong REPORT sau khi hoàn tất.

Các file `cp3-data.txt`, `cp3-airflow.txt`, `cp3-search.txt` gốc do Hùng cung cấp là bằng chứng upstream. Các file có hậu tố `-local` là kiểm tra lại trên máy Minh. Không commit `.env`, `.llm.env` hoặc log chưa che secret.

**Dừng theo yêu cầu người dùng:** `acceptance-20261215-191114-1.txt` chỉcase1đạt, case2bắt đầu rồi child bịSIGTERM(exit-15). Không tính là lần nghiệm thu hoàn tất. Checklist cuối và issue trong `docs/READINESS.md`.
