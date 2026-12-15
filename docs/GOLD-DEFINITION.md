# Định nghĩa số liệu Gold (nhóm thống nhất)

| Cột | Định nghĩa |
|---|---|
| `confirmed_orders` | số đơn có `status IN ('confirmed','paid')` của khách |
| `confirmed_total_vnd` | **tổng `amount_vnd` của đơn `confirmed` + `paid`** (đơn `draft` không tính) |
| `open_requests` | số yêu cầu hạn mức `status = 'submitted'` |
| `gold_version` | version Delta của `gold/account_facts` tại thời điểm **công bố** (`manifests/latest.json`) |

Cùng một định nghĩa dùng cho: `gold/account_facts`, `gold/region_summary`, `serving.account_features`, `query_gold` (mcp-data) và tài liệu `DOC-ORDER-02` mà agent trích dẫn.
`region_summary`: `account_count`, `confirmed_total_vnd` (tổng của facts), `total_credit_vnd` theo vùng.
API `/facts/{id}` và `/gold/region_summary` luôn đọc **đúng version đã công bố**, không đọc bản Gold chưa qua publish.
Gold chỉ tạo version mới khi nội dung thật sự đổi (chạy lại không làm tăng version).
