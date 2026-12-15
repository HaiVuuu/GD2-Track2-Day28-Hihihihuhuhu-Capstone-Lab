# Kết quả cuối và bàn giao — 15/12/2026

**Phần triển khai/nghiệm thu kỹ thuật của Minh đã hoàn tất.** Xem [báo cáo](../submission/REPORT.md) và [PR#3](https://github.com/HaiVuuu/K5-Track2-Day28-Hihihihuhuhu-Capstone-Lab/pull/3).

## Đã đạt

- 14/14 test offline; static/secret và GitHub Actions đạt.
- CP1: Gemini đúng provider, chat/tool calling, embedding 384, virtual key/budget và DB.
- CP2–CP3: CDC/lakehouse/contract/quarantine/recovery/delete/replay/SQL, Airflow failure/recovery và 45 tài liệu/search/role filter, có log local.
- CP4–CP5: gateway JWT/RBAC/idempotency/A2A, HITL, checkpoint sau restart, sandbox runc và outbound bị chặn.
- CP6: 10/10 scrape targets; 15 panel có mẫu hữu hạn; ảnh Grafana/Langfuse thật; ScrapeDown FIRING khi dừng Pipeline và RESOLVED sau start lại.
- CP7: clone sạch tại commit a6c044e, namespace 9 volume mới chưa tồn tại; `make up` + bootstrap + `make verify` đạt. **3 lần đầy đủ 10/10 liên tiếp**, tổng 30 case; case an toàn 4/7/10 đều 3/3. Cache image/model được dùng lại, không xóa volume cũ.
- Snapshot cuối: 22/22 healthy, RAM 7,58 GiB; runtime thực runc; không OOMKilled. Chi phí gateway quan sát qua hai namespace khoảng USD 0.125163, là ước tính theo token/bảng giá.

## Issue cũ và trạng thái

Key OpenAI invalid đã sửa sang Gemini; RAM Docker đã cấp 12 GiB. vLLM giả lập được thay bằng server ARM native theo SERVICES.md. Sửa MCP JSON datetime, gateway JWT/SSE/namespaced tools, create_agent, HITL/ToolMessage, root trace Langfuse. Giảm thread ClickHouse/Airflow, tắt Redis socket watchdog cho queue; model request có timeout rõ ràng. Bộ 5/10 cũ fail vì restart timeout 60s; ba bộ mới đều đã qua restart thật. Giữ log chẩn đoán cũ để đối chiếu, không tính vào ba bộ đạt.

## Còn bước quy trình nhóm

1. Hải hoặc Hùng review/approve PR#3 theo TASK; merge sau review và kiểm tra xanh. Chưa tự ghi nhận approval hoặc merge.
2. Nhóm nộp link repo công khai lên LMS. Chưa nộp thay khi chưa có thông tin LMS.

Không thiếu data của Hùng, key, cấu hình RAM hoặc bằng chứng nghiệm thu công khai. Chưa kiểm biến thể ẩn của giảng viên, tải đồng thời dài hạn, gVisor thật và Qwen local; xem giới hạn trong REPORT.

## Dùng tiếp

`.env` local đã lưu namespace CP7 thành công để dùng lại dữ liệu vừa nghiệm thu; volume cũ vẫn còn trong Docker. Stack hiện đang chạy. `make status`, `make verify`, `make stop` để quản lý; `make up` bật lại và không reset dữ liệu/budget. Container của lượt CP7 dùng bind mount từ clone trong `.work/cp7-checkout-20261215-201123`; giữ thư mục này khi stack đang chạy. Lần `make up` từ checkout chính sẽ cập nhật mount về checkout chính, giữ cùng volume namespace đã lưu.

Không commit `.env`/`.llm.env`, không gửi key qua chat.
