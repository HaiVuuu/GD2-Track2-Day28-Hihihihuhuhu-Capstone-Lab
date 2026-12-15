# Báo cáo Day 28 — Hihihihuhuhu

Cập nhật **15/12/2026**. **Đã hoàn tất nghiệm thu kỹ thuật CP1–CP7 và 3 bộ acceptance 10/10 liên tiếp.** Platform/tích hợp: Nguyễn Đình Minh — 2A202603867. Bằng chứng fail/diagnostic cũ được giữ và phân biệt rõ.

## 1. Tổng quan

Postgres → Debezium/Kafka → Delta/MinIO → Gold/serving → Agent; tài liệu → embedding qua LiteLLM → Qdrant. Agent dùng JWT/RBAC, MCP gateway, HITL, checkpoint PostgreSQL, A2A và sandbox. Prometheus/Grafana và Langfuse thu metric/trace thật. Data của Hùng đã pull tại `a8aa504` (Data `c877f2c`) và tích hợp vào Compose chính.

```mermaid
flowchart LR
  PG[Postgres CRM/ERP] --> CDC[Debezium + Kafka]
  CDC --> P[Pipeline / Airflow]
  P --> Lake[Delta Lake / MinIO]
  Lake --> Serving[Gold / serving]
  Serving --> MCP[MCP Data/Knowledge/Actions]
  Docs[45 tài liệu] --> P
  P --> G[LiteLLM]
  G --> E[Embedding ARM CPU 384]
  E --> Q[Qdrant]
  Q --> MCP
  A[Agent + Postgres checkpoint] --> G
  G --> MCP
  G --> Gemini[Gemini AI Studio]
  A --> R[Research A2A]
  A --> S[Sandbox runc / network none]
  O[Prometheus/Grafana + Langfuse] -. quan sát .-> A
  O -. quan sát .-> P
  O -. quan sát .-> G
```

## 2. Môi trường

macOS 27.0.1, Apple Silicon arm64; Docker client 27.5.1, 8 CPU. Người dùng đã cấp 12 GiB cho Docker Desktop, engine báo 12.793.094.144 byte (khoảng 11,91 GiB sau phần VM dành riêng). Python host 3.13 trong `.venv`, image Agent Python 3.11. Provider hiện dùng Google AI Studio, LiteLLM model `gemini/gemini-3.5-flash-lite` có tool calling.

Mô hình embedding `paraphrase-multilingual-MiniLM-L12-v2`, revision `e8f8c211226b894fcb81acc59f3b34ba3efd5f42`, khoảng 477 MB, vector chuẩn hóa 384 chiều, max length 512. vLLM CPU amd64 không sẵn sàng trên Rosetta; override ARM64 dùng Sentence Transformers native với cùng model/revision và API OpenAI, hoạt động offline. Compose gốc vẫn giữ vLLM cho x86. Sandbox probe thực tế dùng `runc`, không có runsc trên máy này.

## 3. Service và tài nguyên

4 profile, 5 mạng, **22 service thường trực + 1 job CDC**. Snapshot **2026-12-15 20:31:25 +0700**: tổng **7,760.29 MiB ≈7.58 GiB**, 22/22 healthy, không có OOMKilled. Đây là mẫu tại thời điểm đo, không phải peak; xem `evidence/platform-runtime-summary.json` và `platform-runtime.txt`.

| Service | Trạng thái | RAM dùng / giới hạn | CPU mẫu |
|---|---|---|---|
| agent-api | healthy | 115.6MiB / 512MiB | 0.24% |
| airflow-scheduler | healthy | 494.5MiB / 1.758GiB | 3.64% |
| airflow-webserver | healthy | 959.9MiB / 1.758GiB | 0.21% |
| clickhouse | healthy | 677.3MiB / 3GiB | 5.84% |
| connect | healthy | 725.8MiB / 1.27GiB | 1.29% |
| grafana | healthy | 113.5MiB / 512MiB | 0.26% |
| kafka | healthy | 437.7MiB / 1.172GiB | 3.47% |
| langfuse-web | healthy | 1.021GiB / 3GiB | 0.64% |
| langfuse-worker | healthy | 357MiB / 1.465GiB | 2.67% |
| litellm | healthy | 886.6MiB / 2GiB | 11.04% |
| mcp-actions | healthy | 47.29MiB / 384MiB | 0.20% |
| mcp-data | healthy | 52.35MiB / 384MiB | 0.19% |
| mcp-knowledge | healthy | 47.61MiB / 384MiB | 0.16% |
| minio | healthy | 356MiB / 800MiB | 0.06% |
| pipeline | healthy | 136.9MiB / 2GiB | 0.21% |
| postgres | healthy | 154.4MiB / 1GiB | 1.27% |
| prometheus | healthy | 77.18MiB / 512MiB | 2.27% |
| qdrant | healthy | 289MiB / 1GiB | 0.13% |
| redis | healthy | 16.05MiB / 256MiB | 0.33% |
| research-agent | healthy | 45.6MiB / 384MiB | 0.16% |
| sandbox-runner | healthy | 51.81MiB / 384MiB | 0.19% |
| vllm-embedding | healthy | 672.7MiB / 2GiB | 0.28% |

## 4. Kiểm thử

**30/30 case đạt trong 3 lần liên tiếp**, chạy từ Git clone sạch và namespace volume mới. Từng lần có restart Agent thật, đối chiếu SQL và Langfuse/session/tool span; case an toàn 4/7/10 đạt 3/3. Thời gian dưới đây là tổng thời gian từng case, gồm bước đối chiếu trace và restart; không đồng nhất với latency một câu chat.

| Log trong evidence | Kết quả | Tổng thời gian case |
|---|---|---|
| acceptance-20261215-201908-1.txt | **10/10** | 171.90 s |
| acceptance-20261215-201908-2.txt | **10/10** | 158.57 s |
| acceptance-20261215-201908-3.txt | **10/10** | 195.94 s |

CP7 dùng source commit `a6c044e2b854fb4dc994a9c6a96e3d32166a7d1e`, local Git clone sạch và **9 volume mới** với prefix `vin-day28-cp7-20261215-201123`; xác minh namespace chưa tồn tại trước khi bật. Dùng lại cache image/model đã tải, không xóa volume cũ. `make up` tự bootstrap Data/tài liệu; `make verify` đạt trước 3 lần test. `cp7-clean.txt` ghi các giai đoạn và thời điểm. Sau nghiệm thu, namespace thành công được lưu trong `.env` local để dùng tiếp.

14/14 offline tests đạt (`platform-offline-tests.txt`). Static topology/secret, Compose, promtool config/7 rules/scenarios đạt; GitHub Actions xanh (`platform-ci.txt`). CP1–CP5 local có log riêng; CP6 có 10/10 target, dữ liệu panel, trace và alert drill thực.

Acceptance kiểm SQL toàn bộ credit_requests, CRM/doanh thu nguồn, không ghi trước approval, amount/ID/idempotency, viewer bị chặn backend/MCP, mạng sandbox, citation chính sách và không lộ prompt/key. Các log diagnostic fail/bị dừng trước đó được giữ để minh bạch; không tính vào ba lần đạt ở bảng trên.

## 5. Dữ liệu

Seed kiểm chứng **200 accounts, 2.000 orders, 300 credit_requests**, 45 tài liệu/7 nhóm; cùng seed cho cùng bytes, seed khác đổi output. Nguồn là dữ liệu doanh nghiệp **giả lập** được commit công khai; `synthetic-data-proof.txt` đối chiếu với DB local. Acceptance tạo thêm credit request giả lập nên số dòng sau test lớn hơn seed.

CP2–CP3 local xác minh bronze 2.500 bản ghi ban đầu, silver 200/2.000/300, Gold 200 khách; doanh thu confirmed + paid thống nhất với SQL. Contract vượt trần không publish Gold; DAG fail chặn downstream, phục hồi sau trả lại nguồn. Delete loại khách khỏi serving; replay không đổi Gold. Search DOC-CREDIT-03 nằm top 3, viewer không thấy tài liệu analyst/admin, có tài liệu injection để kiểm tra an toàn.

## 6. An toàn

Secret sinh ngẫu nhiên tối thiểu 24 ký tự, `.env`/`.llm.env` mode 600 và gitignored; provider key chỉ vào LiteLLM. Ba virtual key có allowlist/budget riêng, bootstrap lặp lại không reset spend. PostgreSQL có 7 role, grants theo nhiệm vụ. MCP xác thực JWT lại; gateway lỗi được báo rõ, không fallback âm thầm. StructuredContent datetime đã được encode đúng JSON.

Sandbox con dùng network none, hardening theo cấu hình; probe kết nối 1.1.1.1:443 bị chặn. Docker socket chỉ mount runner, không publish TCP; người có quyền điều khiển runner vẫn có quyền đáng kể trên Docker daemon. Scanner checkout so với secret local và mẫu key/JWT/private key; `secret-history.txt` kiểm các blob lịch sử tại revision ghi trong log, không phải chứng nhận mọi secret chưa biết đều không tồn tại.

## 7. Quan sát

Prometheus **10/10 targets UP**, rule evaluation healthy. Dashboard 16 panel, **15 panel có mẫu hữu hạn** trong CP6; panel alerts có thể rỗng khi không có cảnh báo và không được điền số giả. Đã sửa tên metric theo LiteLLM đang chạy. Ảnh thật: `cp6-grafana.png`, `cp6-grafana-costs.png`, `cp6-langfuse.png`.

SLO availability/p95 có điều kiện lượng chat; PipelineStalled dựa heartbeat bronze cả khi nguồn không đổi; lỗi contract/precondition được tính. **Alert drill thực đạt:** dừng Pipeline → ScrapeDown FIRING → start lại cùng container → RESOLVED; xem `alert-drill-live.txt`. Ngưỡng p95 là mục tiêu theo dõi, không phải cam kết mọi câu nhiều bước đều dưới 20 giây.

Langfuse có root `agent-chat`, session `<user>:<thread>`, tool span (gồm approval), và trace LiteLLM. Correlation dùng metadata/header riêng, không dùng chung W3C root vì callback proxy từng ghi đè tên root Agent. Redis queue đã tắt socket watchdog cho kết nối chờ theo cấu hình chính thức; ClickHouse giảm thread nền và Airflow giảm parallelism. Ba bộ acceptance xác minh trace theo từng case.

## 8. Chi phí LLM

Gemini 3.5 Flash Lite cấu hình **USD/token**: input **0.00000030**, output **0.00000250** (USD 0,30/2,50 trên một triệu token), theo [bảng giá Google](https://aistudio.google.com/docs/pricing). Số LiteLLM là ước tính theo token và bảng giá; chưa xác nhận hóa đơn Google hoặc mức miễn phí của tài khoản.

| Virtual key | Budget USD | Spend ước tính trong namespace CP7, USD |
|---|---|---|
| AGENT_LITELLM_KEY | 1.00 | 0.07133880 |
| RESEARCH_LITELLM_KEY | 0.50 | 0.00300940 |
| EMBED_LITELLM_KEY | 0.10 | 0.00000000 |

Snapshot trước CP7: **USD 0.05081453** (`runtime-before-clean.json`). Namespace CP7: **USD 0.07434820**. Cộng hai snapshot gateway: **USD 0.12516273**. Callback/spend có thể cập nhật trễ; các probe trực tiếp provider trước khi chốt model không nằm trong tổng gateway. Embedding chạy local, cost 0. Budget là hạn mức, không phải số tiền đã tiêu. Không khẳng định đây là chi phí lịch sử toàn bộ nhóm hoặc tiền thực bị trừ.

## 9. Lỗi thật và cách xử lý

| Lỗi quan sát | Nguyên nhân / sửa |
|---|---|
| OpenAI invalid_api_key | Key thuộc Google AI Studio; đổi đúng provider/model Gemini, không thay key qua chat |
| Gemini model 2.5 trả 404 | Model cũ không phục vụ; chọn model đã probe thực tế có tool calling |
| Gemini từ chối temperature=0 | Model không hỗ trợ; LiteLLM drop_params bỏ tham số |
| vLLM amd64 không ready trên Mac | Rosetta/kiến trúc; dùng embedding native ARM64 cùng model và API |
| ClickHouse health thất bại | IPv6 disabled; bind IPv4, health 127.0.0.1 |
| Langfuse web health ECONNREFUSED | Next.js bind hostname container; HOSTNAME=0.0.0.0 |
| MCP structuredContent datetime lỗi JSON | Dùng jsonable_encoder trước JSONResponse; có regression test |
| Langfuse root bị đổi tên | Callback LiteLLM nhận cùng W3C trace; tách root và tương quan bằng metadata |
| Resume không hiện tool đã chạy | AI call nằm trong checkpoint; đọc thêm ToolMessage để trả tool_calls |
| Build cache chiếm đĩa | Người dùng đã cho phép prune cache không dùng; dọn báo 56,02 GB, giữ image/container/volume |
| Gateway đọc policy timeout | CPU tải cao; giảm thread ClickHouse và parallelism Airflow, chạy lại nghiệm thu |
| Panel spend/token trống | Tên metric cũ; đổi sang litellm_spend_metric_total / litellm_total_tokens_metric_total |

## 10. Hạn chế và bàn giao

Các checkpoint kỹ thuật và 3 lần acceptance công khai đã đạt. Chưa kiểm chứng bộ biến thể ẩn của giảng viên, tải đồng thời dài hạn, gVisor thật hoặc Qwen local. Sandbox thực dùng runc cứng hóa; Docker socket là ranh giới tin cậy của runner. Embedding ARM native là ngoại lệ được SERVICES.md cho phép, cùng model/revision/API/384 chiều.

CP7 là clone sạch và volume mới trên cùng Docker host, có dùng cache image/model, không phải máy vật lý mới. Một số bước nhiều tool/sandbox/A2A có thể vượt mục tiêu20s; thời gian các case gồm cả kiểm trace/restart. Các lỗi cold start/ingestion từng gặp được giữ trong diagnostic và bảng lỗi, không che bằng kết quả giả.

Phần Minh được đưa vào PR#3 để thành viên khác review theo TASK; chưa tự ghi nhận approval/merge. Còn bước quy trình của nhóm: review/approve chéo, merge sau khi đạt kiểm tra và nộp link repo trên LMS. Không tự thực hiện thay lời review của thành viên khác.

## 11. Đóng góp

| Thành viên | Đóng góp | Dấu vết |
|---|---|---|
| Nguyễn Đình Vũ Hải / HaiVuuu | Agent/MCP/A2A/sandbox/auth/tests ban đầu | acf4709, merge b926e6f |
| Vũ Tiến Hùng / hungvueducation-hash | Data/CDC/Lakehouse/Airflow/RAG | c877f2c, merge a8aa504 |
| Nguyễn Đình Minh / minhh25 | Compose/lifecycle/LiteLLM/observability; tích hợp/sửa Agent-gateway-trace; nghiệm thu/bằng chứng/báo cáo | 3c2c63a, ec8c5ac, a6c044e, 40ccfce và commit bằng chứng cuối; [PR#3](https://github.com/HaiVuuu/K5-Track2-Day28-Hihihihuhuhu-Capstone-Lab/pull/3) |

Giữ nguyên lịch sử, không squash xóa dấu vết. Review/approve của người khác chưa được ghi nhận khi chưa diễn ra.
