# Bàn giao khi dừng — 15/12/2026, khoảng 19:13 (UTC+7)

**Đã dừng theo yêu cầu người dùng.** Không chạy tiếp acceptance, build hoặc gọi Gemini. Đã yêu cầu dừng riêng stack `vin-day28`; giữ volume/dữ liệu, API key local, image và toàn bộ thay đổi mã. Chưa commit/push/PR phần Minh. Xem log dừng `.work/stopped-on-user-request.log` (local, không nộp như log nghiệm thu).

## 1. Vì sao chạy lâu / issue đang có

| Mức | Issue quan sát được | Ảnh hưởng và trạng thái |
|---|---|---|
| P1 | Agent khởi động lại lâu hơn ngưỡng chờ 60 giây | Suite đầy đủ `acceptance-20261215-190607-1.txt` đạt **5/10**: case6 timeout health sau restart; case7–10 mất kết nối khi Agent chưa phục hồi. Sau đó Agent đã healthy trở lại. Đã đổi timeout test thành300s, **chưa nghiệm thu xong** thay đổi này. Chưa chứng minh checkpoint sau restart ở case6. |
| P1 | Gateway đọc policy từng timeout | Lần `185846` fail case3 `/tools/call get_document` HTTP400 với detail rỗng; client gateway có timeout25s. Lần sau case3 đã đạt. Cần xác định/tối ưu độ trễ và đảm bảo ổn định, không chỉ tăng timeout. |
| P1 | CPU tải cao khi chạy toàn bộ stack | Host load average đo khoảng26,6; ClickHouse có693 thread, Airflow scheduler dùng CPU cao. Đã giảm thread nền ClickHouse (đo lại157), giảm Airflow parallelism4/parsing1 và giảm tần suất parse; **chưa có bộ10 case đạt sau tuning**. Đây là yếu tố có thể góp phần gây timeout, chưa chứng minh là nguyên nhân duy nhất. |
| P2 | Langfuse ingestion trễ | Worker có log socket timeout30s/missing lock/stalled job; truy vấn trace đôi lúc RemoteProtocolError. Đã tránh trace root bị callback LiteLLM ghi đè, dùng Connection:close và retry GET. Trace thật đã xuất hiện, ảnh đã kiểm tra; độ ổn định ingestion vẫn cần kiểm lại. |
| P2 | Kafka healthcheck timeout | CLI list topic vượt timeout5s dù từng trả danh sách topic. Đã sửa cấu hình timeout20s/interval30s, **chưa triển khai và xác minh cấu hình mới**. Không tự kết luận Kafka mất dữ liệu; CP2–CP3 trước đó đã đạt. |
| P2 | Airflow khởi động chậm sau recreate | Scheduler đã healthy; lần đọc trạng thái cuối webserver còn starting. Log cho thấy migration xong và Gunicorn bắt đầu, chưa có xác nhận cuối webserver healthy trước khi dừng. |

Docker RAM và API key **không còn là mục thiếu**: người dùng đã cấp12GiB trong UI (engine khoảng11,91GiB) và Gemini đã gọi thành công. Không thiếu data của Hùng.

## 2. Những gì đã hoàn thành và có bằng chứng

- Pull Data của Hùng `a8aa504`/`c877f2c`, tích hợp Compose22 dịch vụ +1job, cấu hình mạng/secret/budget/quan sát.
- **14/14 offline tests**; static topology/secret và promtool đạt ở lần kiểm gần nhất.
- **CP1 đạt:** Gemini qua LiteLLM, embed384, budget/key, logical WAL/vector.
- **CP2–CP3 local đạt:** bootstrap seed/Gold/45docs, CDC/contract/quarantine/recovery/delete/replay/SQL, Airflow fail chặn publish và recovery, search/role filter.
- **CP4–CP5 kiểm riêng đạt:** gatewayJWT/RBAC/idempotency/A2A/sandbox thực runc, mạng outbound bị chặn.
- **CP6 API đạt lần đầu:**10/10 targets,13panel có dữ liệu hữu hạn, Agent root/session/tool và LiteLLM trace. Đã sửa tên metric spend/token nhưng chưa kiểm CP6 lại sau sửa. Ảnh `cp6-grafana.png`, `cp6-langfuse.png` đã xem lại, có biểu đồ/trace thật.
- Agent chuyển `create_agent`, sửa schema tool bị từ chối, datetime JSON MCP, ToolMessage sau resume, HITL approval span và root trace.

## 3. Chính xác còn thiếu để nộp bài cuối

1. **Ổn định runtime:** xử lý/tái kiểm startup Agent, timeout gateway/Langfuse, Kafka health, Airflow web. Kiểm tra cả22 dịch vụ healthy trước nghiệm thu; đo latency thay vì chỉ nới timeout.
2. **Acceptance đủ10/10 trong3lần liên tiếp**, có restart thật và case an toàn4/7/10 đạt3/3. Hiện **chưa có lần10/10**. Bộ5/10 không được coi là đạt. Case7–10 ở bộ này không có kết luận nghiệp vụ vì lỗi kết nối.
3. **CP7 từ môi trường sạch:** dựng từ checkout sạch/bộ volume mới, bootstrap dữ liệu, `make up && make test` và lưu bằng chứng. Cơ chế `DAY28_VOLUME_PREFIX` đã chuẩn bị trong Compose, **chưa chạy**; không xóa volume hiện có để giả lập hoàn tất.
4. **CP6 còn alert drill:** dừng Pipeline → ScrapeDown firing → bật lại → resolved, lưu log. Chưa chạy drill. Chạy lại cp6 để xác minh metric spend/token đã sửa và trạng thái cuối.
5. **Số đo và báo cáo cuối:** snapshot RAM/CPU sau tuning, thời gian/latency từng case, spend từng key/tổng sau nghiệm thu (phân biệt giá ước tính với hóa đơn Google/free tier). Hiện có snapshot trước tuning khoảng8,05GiB và ảnh thật; REPORT vẫn ghi rõ các mục chưa hoàn tất.
6. **Git và bàn giao nhóm:** quét secret checkout/lịch sử lại sau thay đổi cuối; commit nhánh`feat/infra-litellm-obs` với tác giả Minh, push/PR, thành viên khác review/approve rồi merge theo TASK. Hiện mọi thay đổi phần Minh còn local, chưa có SHA/PR.
7. **Nộp bài:** xác minh repo công khai clone/chạy được, đủ evidenceCP1–CP7/report/demo và lịch sử3người; nộp link LMS. Chưa thực hiện.

## 4. Log nghiệm thu cần hiểu đúng

- `acceptance-20261215-183938-1.txt`: diagnostic bị dừng sau lỗi trace.
- `acceptance-20261215-185846-1.txt`: diagnostic bị dừng sau timeout policy.
- `acceptance-20261215-190607-1.txt`: đầy đủ **5/10**, case6restart timeout,7–10mất kết nối.
- `acceptance-20261215-191114-1.txt`: **người dùng yêu cầu dừng**, case1đạt, đã bắt đầucase2; exit-15. Không coi là suite hoàn tất hoặc lỗi nghiệp vụ mới.
- `diagnostic-acceptance-*`: chỉcaseđượcchọn, không thaybộ10.

## 5. Tiếp tục vào lần sau

Đọc file này và REPORT trước. Không in key/password. Kiểm tra thay đổi local, `make check` và14testoffline; bật lại bằng`make up` (tự chọn overrideARM64), chờ đủ22healthy và kiểm tra log startup. Tái hiện riêngcase6trước, rồi mới chạy full10 và3lần liên tiếp. Chỉ chuyển sangCP7/alertdrill/chốtgit khi các issue đã rõ. Không chạy thêm lời gọiLLM khi người dùng chưa yêu cầu tiếp tục.
