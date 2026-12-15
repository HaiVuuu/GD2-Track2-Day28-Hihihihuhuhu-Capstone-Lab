# Bằng chứng nghiệm thu — 15/12/2026

## Kết quả cuối

- `cp7-clean.txt`, `cp7-bootstrap.txt`: clone sạch/namespace volume mới, bootstrap, verify và3 lần acceptance.
- `acceptance-20261215-201908-1.txt`, `-2.txt`, `-3.txt`: **mỗi lần10/10, liên tiếp**. Thời gian case171,90 s /158,57 s /195,94 s; có SQL/trace và restart thật. Không dùng log diagnostic thay cho full suite.
- `cp1-core.txt`: Gemini/embedding 384, key/budget, Postgres, metric.
- `cp2-cp3-local.txt`, `cp3-airflow-local.txt`, `cp3-search-local.txt`: kiểm Data/Airflow/search local; `cp2-cp3-bootstrap.txt` là lần bootstrap ban đầu.
- `cp4-cp5-live.txt`: MCP/JWT/RBAC/idempotency/A2A/sandbox thực.
- `cp6-live.txt`, `alert-drill-live.txt`:10targets, dữ liệu panel/trace, ScrapeDown FIRING/RESOLVED.
- `cp6-grafana.png`, `cp6-grafana-costs.png`, `cp6-langfuse.png`: ảnh UI thật sau nghiệm thu, đã xem lại.
- `final-verification.txt`, `platform-runtime.txt`, `platform-runtime-summary.json`: trạng thái/RAM/CPU/runtime/spend cuối. Snapshot là mẫu, không phải peak; `runtime-before-clean.json` giữ spend namespace cũ để cộng, không mất dấu chi phí sau thay volume.
- `platform-offline-tests.txt`:14 test; `platform-static-checks.txt`, `platform-ci.txt`, `secret-history.txt`: static/CI/secret.
- `platform-prometheus-config.txt`, `platform-promtool-rules.txt`, `platform-promtool-tests.txt`: scrape,7 rule và scenario SLO. `integration-data-seed.txt`, `integration-postgres-data.txt`: seed determinism và DB riêng. `platform-model.txt`: revision/checksum. `synthetic-data-proof.txt`: dữ liệu dùng provider là seed giả lập công khai.

## Log lịch sử / diagnostic

Các acceptance183938/185846 bị dừng sau lỗi trace/gateway;190607 đạt5/10 do timeout restart60s, các case sau mất kết nối;191114 bị dừng theo yêu cầu người dùng. `diagnostic-acceptance-*` chỉ chạy case được chọn:200349 timeout ở chat đầu,200927 case 6 đạt sau restart 17,03s. Không tính các log này vào ba lần full suite đạt.

Các file cp3-data/cp3-airflow/cp3-search gốc là bằng chứng upstream của Hùng; hậu tố `-local` là tái kiểm trên máy Minh. Preflight/smoke cũ được giữ để thấy lịch sử, không đại diện trạng thái cuối.

Không commit secret hoặc log chưa che credential. Chi tiết số đo, lỗi và giới hạn trong `submission/REPORT.md`.
