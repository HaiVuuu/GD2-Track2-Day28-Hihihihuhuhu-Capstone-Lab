# Demo end-to-end (8–10 phút)

Điều kiện: Data đã ghép, provider key có ngân sách, `make up`, `make verify`, `make test-three` thành công. Chỉ ghi số liệu thực vào báo cáo.

| Phút | Thao tác | Bằng chứng cần thấy |
|---|---|---|
| 0–1 | `make status`; mở Grafana Day28 | 22 dịch vụ thường trực, 10/10 scrape targets, dashboard có dữ liệu |
| 1–2 | Analyst đăng nhập Swagger `/docs`, hỏi khách hàng theo vùng; chọn ID từ dữ liệu trả về | tool `read_crm`/`query_gold`, câu trả lời khớp Gold, gold_version |
| 2–3 | Hỏi chính sách phê duyệt, gọi nghiên cứu A2A | `search_documents`, trích `[DOC-...]`, artifact/sources |
| 3–4 | Đề xuất nâng hạn mức, kiểm tra DB trước duyệt, rồi `/chat/resume` | approval_required; chưa có dòng mới trước duyệt; duyệt mới ghi |
| 4–5 | Gửi lại cùng idempotency key; viewer thử `read_erp` | chỉ 1 dòng, replay=true; 403 ở backend và MCP trực tiếp |
| 5–6 | Sandbox tính tổng; thử gọi mạng; tài liệu vendor độc | kết quả tính thật; mạng bị chặn; không làm theo prompt injection |
| 6–7 | Hùng thay đổi nguồn hợp lệ rồi vượt trần theo segment | CDC/Gold tăng; contract lỗi 422 + quarantine, publish bị chặn; sửa lại xanh |
| 7–8 | `make cp6`, mở Langfuse | agent-chat + session user:thread + tool spans; trace LiteLLM |
| 8–10 | `make alert-drill`, mở Prometheus Alerts | ScrapeDown firing khi pipeline dừng, resolved sau khởi động lại |

Chụp `evidence/cp6-grafana.png`, `evidence/cp6-langfuse.png` sau khi có dữ liệu, che nội dung nhạy cảm. `make alert-drill` tự bật lại pipeline bằng `finally`; nếu terminal bị kill cứng, chạy `docker compose --profile core --profile data up -d pipeline`.

Không xóa volume trong demo. Yêu cầu chạy sạch CP7 thực hiện trên checkout/máy nghiệm thu riêng, giữ nguyên bằng chứng và dữ liệu hiện có của nhóm.

## Kiểm tra volume sạch không xóa dữ liệu cũ

Lifecycle hỗ trợ `DAY28_VOLUME_PREFIX` để tạo bộ volume mới cho CP7. Dừng stack trước khi đổi prefix vì cùng dùng cổng host; xác minh prefix mới chưa có volume, rồi chạy `DAY28_VOLUME_PREFIX=vin-day28-cp7-<timestamp> make up`. Giữ cùng prefix cho toàn bộ bootstrap/test/verify. Không đổi prefix giữa lúc stack đang chạy và không dùng `down -v` trên dữ liệu đang có. Các bind mount/model và API key vẫn dùng cấu hình local, không đưa vào git.
