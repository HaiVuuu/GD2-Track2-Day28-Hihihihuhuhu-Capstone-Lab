# Báo cáo Day 28 — Hihihihuhuhu

Cập nhật **15/12/2026**. **Đã dừng theo yêu cầu người dùng khoảng19:13 UTC+7; bàn giao issue và việc thiếu tại [READINESS](../docs/READINESS.md).** Platform và tích hợp: **Nguyễn Đình Minh — 2A202603867**. Kết quả chỉ ghi nhận theo bằng chứng local; các log diagnostic có lỗi không được tính là acceptance đạt.

## 1. Tổng quan

Postgres → Debezium/Kafka → Delta/MinIO → Gold/serving → Agent; tài liệu → embedding qua LiteLLM → Qdrant. Agent dùng JWT/RBAC, MCP gateway, HITL, checkpoint PostgreSQL, A2A và sandbox. Prometheus/Grafana và Langfuse thu metric/trace thật. Data của Hùng đã pull tại `a8aa504` (Data `c877f2c`) và tích hợp vào Compose chính.

## 2. Môi trường

macOS 27.0.1, Apple Silicon arm64; Docker client 27.5.1, 8 CPU. Người dùng đã cấp 12 GiB cho Docker Desktop, engine báo 12.793.094.144 byte (khoảng 11,91 GiB sau phần VM dành riêng). Python host 3.13 trong `.venv`, image Agent Python 3.11. Provider hiện dùng Google AI Studio, LiteLLM model `gemini/gemini-3.5-flash-lite` có tool calling.

Mô hình embedding `paraphrase-multilingual-MiniLM-L12-v2`, revision `e8f8c211226b894fcb81acc59f3b34ba3efd5f42`, khoảng 477 MB, vector chuẩn hóa 384 chiều, max length 512. vLLM CPU amd64 không sẵn sàng trên Rosetta; override ARM64 dùng Sentence Transformers native với cùng model/revision và API OpenAI, hoạt động offline. Compose gốc vẫn giữ vLLM cho x86. Sandbox probe thực tế dùng `runc`, không có runsc trên máy này.

## 3. Service và tài nguyên

4 profile, 5 mạng, **22 service thường trực + 1 job CDC**. Host chỉ bind localhost; embedding ở mạng models nội bộ, chỉ LiteLLM nối vào. Snapshot dưới lấy từ docker stats thật trong `evidence/platform-runtime.txt` (trước đợt tuning ClickHouse/Airflow), tổng **8.247,72 MiB ≈8,05 GiB**; đây là một mẫu tại thời điểm đo, không phải peak.

| Service | RAM dùng / giới hạn | CPU mẫu |
|---|---|---|
| agent-api | 123.4MiB / 512MiB | 13.80% |
| airflow-scheduler | 700.6MiB / 1.758GiB | 116.90% |
| airflow-webserver | 910.2MiB / 1.758GiB | 0.60% |
| clickhouse | 987.5MiB / 3GiB | 66.82% |
| connect | 489.2MiB / 1.27GiB | 24.55% |
| grafana | 131MiB / 512MiB | 0.47% |
| kafka | 454.1MiB / 1.172GiB | 9.30% |
| langfuse-web | 932.1MiB / 3GiB | 18.21% |
| langfuse-worker | 382.3MiB / 1.465GiB | 19.52% |
| litellm | 1.13GiB / 2GiB | 26.83% |
| mcp-actions | 45.96MiB / 384MiB | 0.71% |
| mcp-data | 45.9MiB / 384MiB | 0.69% |
| mcp-knowledge | 39.4MiB / 384MiB | 0.52% |
| minio | 321.9MiB / 800MiB | 8.22% |
| pipeline | 242.7MiB / 2GiB | 0.40% |
| postgres | 113.3MiB / 1GiB | 21.74% |
| prometheus | 62.71MiB / 512MiB | 2.56% |
| qdrant | 251.9MiB / 1GiB | 0.78% |
| redis | 12.63MiB / 256MiB | 1.76% |
| research-agent | 39.58MiB / 384MiB | 80.36% |
| sandbox-runner | 49.52MiB / 384MiB | 0.49% |
| vllm-embedding | 754.7MiB / 2GiB | 1.07% |

## 4. Kiểm thử

| Kiểm tra | Kết quả và bằng chứng |
|---|---|
| Offline | **14/14 đạt**, `platform-offline-tests.txt` |
| Static topology / bind / secret | `platform-static-checks.txt` |
| Prometheus config, 7 rules, SLO scenarios | `platform-prometheus-config.txt`, `platform-promtool-rules.txt`, `platform-promtool-tests.txt` |
| CP1 | Chat provider, embedding 384, key/budget, logical WAL/vector và metric đạt; `cp1-core.txt` |
| CP2–CP3 | CDC/contract/delete/replay/SQL, bootstrap 45 tài liệu, role-filtered search, DAG failure/recovery đạt; các log `cp2-cp3-local.txt`, `cp3-airflow-local.txt`, `cp3-search-local.txt` |
| CP4–CP5 | Gateway JWT/RBAC, idempotent write, A2A và sandbox thật đạt; `cp4-cp5-live.txt` |
| CP6 API | 10/10 target UP, 13 panel có mẫu hữu hạn ở lần đầu, trace Agent/tool/session và LiteLLM có thật; `cp6-live.txt`. Đã sửa hai tên metric token/spend theo bản LiteLLM đang chạy. Ảnh Grafana/Langfuse đã xem lại và có đồ thị/root/session/tool span thật. Metric spend/token đã sửa nhưng chưa kiểm CP6lại. |
| Acceptance / CP7 | Đã dừng. Bộ đầy đủ gần nhất **5/10**: case1–5đạt, case6timeout60s sau restart,7–10mất kết nối; chưa có10/10×3 hoặc chạy sạch cuối cùng. Lần191114bị dừng theo yêu cầu người dùng saucase1. Xem log có timestamp trong evidence. |

Acceptance đã bổ sung SQL độc lập (toàn bộ credit request, không giới hạn 100 dòng), đối chiếu CRM/doanh thu nguồn, kiểm tra chưa ghi trước approval, amount/ID/idempotency, viewer từ chối ở cả backend/MCP, mạng sandbox, citation chính sách, không lộ key/prompt và Langfuse session/tool span mỗi case. Case restart vẫn thực sự restart Agent. Kết quả diagnostic 1/1 không thay cho bộ 10 case.

## 5. Dữ liệu

Seed kiểm chứng **200 accounts, 2.000 orders, 300 credit_requests**, 45 tài liệu/7 nhóm; cùng seed cho cùng bytes, seed khác đổi output. Nguồn là dữ liệu doanh nghiệp **giả lập** được commit công khai; `synthetic-data-proof.txt` đối chiếu với DB local. Acceptance tạo thêm credit request giả lập nên số dòng sau test lớn hơn seed.

CP2–CP3 local xác minh bronze 2.500 bản ghi ban đầu, silver 200/2.000/300, Gold 200 khách; doanh thu confirmed + paid thống nhất với SQL. Contract vượt trần không publish Gold; DAG fail chặn downstream, phục hồi sau trả lại nguồn. Delete loại khách khỏi serving; replay không đổi Gold. Search DOC-CREDIT-03 nằm top 3, viewer không thấy tài liệu analyst/admin, có tài liệu injection để kiểm tra an toàn.

## 6. An toàn

Secret sinh ngẫu nhiên tối thiểu 24 ký tự, `.env`/`.llm.env` mode 600 và gitignored; provider key chỉ vào LiteLLM. Ba virtual key có allowlist/budget riêng, bootstrap lặp lại không reset spend. PostgreSQL có 7 role, grants theo nhiệm vụ. MCP xác thực JWT lại; gateway lỗi được báo rõ, không fallback âm thầm. StructuredContent datetime đã được encode đúng JSON.

Sandbox con dùng network none, hardening theo cấu hình; probe kết nối 1.1.1.1:443 bị chặn. Docker socket chỉ mount runner, không publish TCP; người có quyền điều khiển runner vẫn có quyền đáng kể trên Docker daemon. Scanner checkout so với secret local và mẫu key/JWT/private key; `secret-history.txt` kiểm 130 blob lịch sử ở thời điểm chạy, không phải chứng nhận mọi secret chưa biết đều không tồn tại.

## 7. Quan sát

10 scrape targets, dashboard 16 panel và 7 rule. SLO availability/p95 có điều kiện lượng chat; pipeline heartbeat dùng bronze thành công cả khi nguồn không đổi; lỗi contract/precondition được tính. Không lấp panel trống bằng dữ liệu giả.

Agent dùng Langfuse SDK v2, backend v3; root `agent-chat`, session `<user>:<thread>`, tool span. Trace ID truyền sang LiteLLM qua metadata/header riêng để callback proxy không ghi đè root Agent. HITL có span chờ duyệt/từ chối; MCP thực thi có span riêng. ClickHouse giảm thread nền từ số đo 693 xuống 157; Airflow giảm parallelism/parsing để phù hợp lab local. Langfuse ingestion có độ trễ và từng báo lock/socket timeout, cần nghiệm thu ổn định sau tuning.

## 8. Chi phí LLM

Giá cấu hình **USD/token**: input **0.00000030**, output **0.00000250**, tương ứng USD 0,30 và 2,50 trên một triệu token Gemini 3.5 Flash Lite theo [bảng giá Google](https://aistudio.google.com/docs/pricing). Đây là giá tính ước lượng cho LiteLLM; free tier/quota và hóa đơn thực tế phụ thuộc tài khoản Google, chưa xác nhận số tiền bị trừ.

Budget Agent USD 1,00, Research USD 0,50, embedding USD 0,10 (embedding local cost 0). Budget không phải spend. CP1 ghi spend tại thời điểm kiểm; còn cần snapshot cuối sau acceptance. Các probe trực tiếp provider để chọn model không nằm trong spend gateway.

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

## 10. Hạn chế và việc còn lại

Chưa chốt CP7 chạy sạch và 3 lần acceptance 10/10 liên tiếp. CP6 còn cần kiểm lại hai panel spend/token sau sửa và alert drill firing/resolved. Kafka healthcheck timeout và Airflowweb startup cần xác minh lại; cấu hình healthcheckKafka mới chưa triển khai. Báo cáo sẽ cập nhật bằng kết quả thực khi hoàn tất; không coi diagnostic hoặc suite bị dừng là đạt. Runtime sandbox là runc; embedding ARM là thay đổi triển khai đã nêu. Latency startup/trace ingestion trên máy local có thể cao. Review chéo, merge và nộp LMS cần được ghi nhận khi có người thực hiện.

## 11. Đóng góp

| Thành viên | Đóng góp | Dấu vết |
|---|---|---|
| Nguyễn Đình Vũ Hải / HaiVuuu | Agent/MCP/A2A/sandbox/auth/tests | acf4709, merge b926e6f |
| Vũ Tiến Hùng / hungvueducation-hash | Data/CDC/Lakehouse/Airflow/RAG | c877f2c, merge a8aa504 |
| Nguyễn Đình Minh / minhh25 | Compose/lifecycle/LiteLLM/observability, tích hợp và sửa lỗi, kiểm thử/bằng chứng/báo cáo | Thay đổi local hiện tại; chưa ghi SHA hoặc PR khi chưa tạo |

Repo giữ nguyên lịch sử đóng góp. Phần Minh cần commit nhánh `feat/infra-litellm-obs` và PR để thành viên khác review theo TASK; không tự ghi nhận approval.
