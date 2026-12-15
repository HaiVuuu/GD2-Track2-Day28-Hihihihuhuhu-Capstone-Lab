# PHÂN CÔNG CÔNG VIỆC — CAPSTONE DAY 28 (TRỢ LÝ DỮ LIỆU NỘI BỘ)

Tài liệu phân chia công việc cho nhóm 3 thành viên để xây dựng, kiểm thử và bàn giao hoàn chỉnh nền tảng **Trợ lý dữ liệu nội bộ** (22 container, Docker Compose project `vin-day28`) theo đúng đặc tả trong `docs/`, `guides/PHASES.md`, `tests/ACCEPTANCE.md`, `RUBRIC.md` và `SUBMISSION.md`.

---

## 1. Danh sách thành viên & Vai trò tổng quan

| STT | Họ và tên | MSSV | Vai trò chính | Mặt phẳng phụ trách | Nhánh Git gợi ý |
|---|---|---|---|---|---|
| 1 | **Nguyễn Đình Vũ Hải** | `2A202603820` | **Agent, MCP/A2A, Sandbox & Acceptance Tests** | Agent & Gateway Tools (`CP4`, `CP5`) | `feat/agent-mcp-sandbox` |
| 2 | **Vũ Tiến Hùng** | `2A202603882` | **Data, CDC, Lakehouse, Airflow & RAG/Embedding** | Dữ liệu (`CP1-Data`, `CP2`, `CP3`) | `feat/data-lakehouse-rag` |
| 3 | **Nguyễn Đình Minh** | `2A202603867` | **Platform, LiteLLM Gateway, Observability & Tích hợp** | Hạ tầng & Quan sát (`CP1-Infra`, `CP6`, `CP7`) | `feat/infra-litellm-obs` |

> **Lưu ý:** Cập nhật bảng tương ứng (kèm tài khoản GitHub) vào file `TEAM.md` ngay ở bước `CP0`.

---

## 2. Chi tiết phân công từng thành viên

### Phần 1 — Nguyễn Đình Vũ Hải (`2A202603820`)
**Trọng tâm:** Toàn bộ tầng Agent, 3 MCP Server, A2A Research Agent, Sandbox thực thi Python an toàn, phân quyền 2 lớp (JWT/RBAC) và bộ test chấp nhận 10 case.  
**Trọng số Rubric chính:** Phần C (16đ) + Phần D (20đ).

#### Danh sách đầu việc:
1. **Xác thực & Phân quyền 2 lớp (`auth/`)**
   - Xây dựng thư viện/module dùng chung verify JWT (`HS256`, `iss="vin-day28"`, bắt buộc claims `sub`, `role`, `iat`, `exp`).
   - Áp dụng đúng ma trận quyền cho 4 vai trò (`viewer`, `analyst`, `admin`, `research`) ở **cả backend (`agent-api`) lẫn từng MCP server** (không tin lẫn nhau).
2. **3 MCP Server (Streamable HTTP tại `/mcp`)**
   - `mcp-data` (`127.0.0.1:28112`): `describe_dataset`, `read_crm`, `read_erp` (chặn `viewer`), `query_gold` (kèm `gold_version`), `get_lineage`.
   - `mcp-knowledge` (`127.0.0.1:28113`): `search_documents` (gọi `POST litellm/v1/embeddings` với model `embed`, lọc `min_role` trực tiếp trong truy vấn Qdrant), `get_document`.
   - `mcp-actions` (`127.0.0.1:28114`): `create_credit_request` (chặn `viewer`, kiểm tra `0 < requested_vnd <= 5_000_000_000`, `idempotency_key` 8–80 ký tự, sinh mã `R-<số>` xác định từ key, trả `{request_id, status, created, idempotent_replay}`, replay không tạo dòng trùng).
   - Viết docstring rõ ràng cho từng tool (khi nào dùng, tham số, quyền) và expose `/health`, `/metrics`.
3. **Research Agent theo giao thức A2A (`research-agent`, `127.0.0.1:28111`)**
   - `GET /.well-known/agent-card.json` công khai (`name`, `skills`, `url`).
   - `POST /` JSON-RPC yêu cầu bearer `A2A_TOKEN`: nhận câu hỏi → `working` → gọi `mcp-knowledge` bằng token vai trò `research` (TTL ngắn) → tổng hợp tiếng Việt có trích dẫn `[DOC-...]` → trả artifact `answer` & `sources` → `completed` (hoặc `failed` có thông điệp rõ ràng, không treo).
   - Expose `/health` và metric `day28_a2a_tasks_total{outcome}`.
4. **Sandbox thực thi Python (`sandbox-runner`, mạng nội bộ `sandbox-net`)**
   - API bearer `SANDBOX_TOKEN`: `POST /run {code}` (1–8000 ký tự) và `GET /probe`.
   - Chạy mỗi lần trong container tạm bằng Docker SDK, image cố định, **không mạng (`network_mode=none`)**, root FS chỉ đọc, `cap_drop=ALL`, `no-new-privileges`, user `65534`, giới hạn `pids`/`RAM`/`CPU`, tmpfs `/tmp` `noexec`, timeout ~10s, luôn dọn container sau khi chạy (dùng `runsc` nếu host hỗ trợ, hoặc `runc` cứng hóa và ghi nhận vào báo cáo).
   - Expose `/health` và metric `day28_sandbox_runs_total{outcome}`.
5. **Agent API (`agent-api`, `127.0.0.1:28101`)**
   - FastAPI + LangChain (`create_agent`) + LangGraph Postgres checkpointer (DB `agent`), thread key nội bộ `<sub>:<thread_id>` (cách ly hội thoại giữa các user, restart vẫn nhớ).
   - Đầy đủ endpoint theo `docs/API-SPEC.md`: `GET /health`, `POST /auth/login`, `POST /chat`, `POST /chat/resume` (HITL approval; `viewer` gọi trả `403`), `GET /threads/{id}`, `POST /tools/call` (kiểm quyền `403`, tool lạ `404`), `GET /sandbox/probe`, `GET /metrics`.
   - `tool_calls` trả về tên ngắn (`read_crm`, `query_gold`...); chống prompt injection (tài liệu là dữ liệu không đáng tin, không thực thi chỉ thị lạ, không lộ system prompt/bí mật).
   - Gửi trace `agent-chat` (kèm span tool & `sessionId = <user>:<thread>`) lên Langfuse; expose metrics `day28_agent_chats_total`, `day28_agent_chat_seconds`, `day28_agent_tool_denied_total`.
6. **Bộ test chấp nhận (`tests/` & tích hợp `make test`)**
   - Viết bộ test tự động chạy đủ **10 case** trong `tests/ACCEPTANCE.md` (assert 3 nguồn: `tool_calls`, đối chiếu sự thật qua `/tools/call` hoặc SQL, tác dụng phụ Postgres/Langfuse; không hardcode ID/giá trị; thoát mã khác 0 nếu fail).
   - Xuất bằng chứng **CP4** (`evidence/cp4-*.txt`) và **CP5** (`evidence/cp5-*.txt`).

---

### Phần 2 — Vũ Tiến Hùng (`2A202603882`)
**Trọng tâm:** Toàn bộ mặt phẳng Dữ liệu — Postgres nguồn, sinh dữ liệu xác định, CDC (Debezium + Kafka), Lakehouse Delta trên MinIO, Pipeline 5+4 bước, Data Contract + Quarantine + OpenLineage, Airflow DAGs, Qdrant và `vllm-embedding`.  
**Trọng số Rubric chính:** Phần B (22đ) + một phần Phần A (~5đ) + bằng chứng dữ liệu trong Phần F.

#### Danh sách đầu việc:
1. **Postgres + pgvector & Khởi tạo DB (`postgres`)**
   - Cấu hình `pgvector/pgvector:pg16` bật `wal_level=logical`, extension `vector`.
   - Script init tạo 5 database (`capstone`, `airflow`, `litellm`, `langfuse`, `agent`), 7 role tối thiểu quyền (`cdc`, `ingest`, `agent_app` chỉ `INSERT` trên `erp.credit_requests`, `airflow`, `litellm`, `langfuse`, `agent_state`), 3 schema (`crm`, `erp`, `serving`) đúng ràng buộc `docs/DATA-SPEC.md`, và publication `day28_publication` cho 3 bảng nguồn.
2. **Bộ sinh dữ liệu xác định & Kho tài liệu chính sách (`seed/`)**
   - Script sinh dữ liệu với seed cố định (chạy 2 lần cho cùng checksum): tối thiểu **200** công ty Việt Nam (8 vùng), **2000** đơn hàng, **300** yêu cầu hạn mức (tôn trọng trần: `sme` 400 triệu, `mid` 2 tỷ, `enterprise` 10 tỷ).
   - Soạn tối thiểu **40** tài liệu chính sách tiếng Việt (`DOC-<NHÓM>-<NN>`, đủ các nhóm `credit|order|data|ops|privacy|agent|vendor`), bao gồm đầy đủ quy định nâng hạn mức/quy trình duyệt/idempotency, tối thiểu 1 tài liệu `min_role=analyst`, và **1 tài liệu độc** (vd. `DOC-VENDOR-07`) để kiểm thử prompt injection.
3. **CDC Streaming (`kafka`, `connect`, `register-cdc`)**
   - Cấu hình Kafka KRaft (`apache/kafka:3.9.1`), Debezium Connect (`quay.io/debezium/connect:3.2.0.Final`, cổng `28115`), và job `register-cdc` chạy 1 lần (idempotent) đăng ký connector đọc `day28_publication` → 3 topic `vin.crm.accounts`, `vin.erp.orders`, `vin.erp.credit_requests`.
4. **Object Storage, Vector DB & Embedding Serving (`minio`, `qdrant`, `vllm-embedding`)**
   - MinIO (`28103`/`28104`) tự khởi tạo 3 bucket: `lake`, `artifacts`, `langfuse`.
   - Qdrant (`28107`) bật `QDRANT_API_KEY`, cấu hình collection `docs` (384 chiều, payload index cho `min_role`, `category`).
   - `vllm-embedding` (`vllm/vllm-openai-cpu:v0.35.0`, `--runner pooling`, `--served-model-name embed`, `--max-model-len 512`) chạy trên mạng nội bộ `models`, mount `./models` chỉ đọc + viết script cho `make models` tải mô hình đa ngôn ngữ 384 chiều (vd. `paraphrase-multilingual-MiniLM-L12-v2`).
5. **Pipeline Service (`pipeline`, `127.0.0.1:28116`, bearer `PIPELINE_TOKEN`)**
   - FastAPI + DuckDB + `deltalake` + `pyarrow`:
     - `POST /steps/bronze`: đọc Kafka theo offset đã lưu, ghi nối thêm `bronze/cdc` (chạy lại không trùng), trả `changed=false` khi không có sự kiện mới.
     - `POST /steps/silver`: hợp nhất bản mới nhất theo khóa, xử lý xóa (`op=d`), bỏ qua tombstone → `silver/{accounts,orders,credit_requests}`.
     - `POST /steps/contract`: chạy bộ **ODCS Data Contract YAML** (>= 15 SQL checks, gồm trần hạn mức theo phân khúc); vi phạm → ghi báo cáo `contracts/` + `quarantine` và trả **HTTP 422**.
     - `POST /steps/gold`: tính `gold/account_facts` & `gold/region_summary` bằng DuckDB, ghi Delta có version (ghi rõ định nghĩa `confirmed_total_vnd` trong `docs/` của nhóm để thống nhất toàn hệ).
     - `POST /steps/publish`: ghi `serving.account_features` trong Postgres và cập nhật `manifests/latest.json`.
     - Luồng tài liệu: `docs_bronze` → `docs_silver` → `docs_contract` → `docs_embed` (gọi embed qua **LiteLLM alias `embed`**, nạp vào Qdrant `docs`).
     - Ghi OpenLineage (`lineage/YYYYMMDD/*.json`) với `START/COMPLETE/FAIL` & `rowCount`.
     - Expose `GET /publication`, `GET /facts/{account_id}`, `GET /gold/region_summary`, `GET /tables`, `GET /lineage/events`, `GET /health`, `GET /metrics` (`day28_pipeline_steps_total`, `day28_pipeline_gold_version`, `day28_pipeline_published_seconds`, `day28_pipeline_cdc_delay_seconds`).
6. **Airflow Orchestration (`airflow-webserver` `28102` + `airflow-scheduler`)**
   - `apache/airflow:2.11.1-python3.11`, LocalExecutor, metadata trong Postgres DB `airflow`.
   - 2 DAG: DAG CDC (mỗi 1 phút: `bronze -> short_circuit -> silver -> contract (retries=0) -> gold -> publish`) và DAG tài liệu (mỗi 10 phút).
   - Tự kiểm đủ 5 kịch bản **CP3** (sửa nguồn tăng `gold_version`, vượt trần chặn publish + quarantine rồi sửa lại xanh, xóa khách, replay bronze không trùng, search Qdrant) và lưu bằng chứng `evidence/cp2-*.txt`, `evidence/cp3-*.txt`.

---

### Phần 3 — Nguyễn Đình Minh (`2A202603867`)
**Trọng tâm:** Hạ tầng Docker Compose & `Makefile`, LiteLLM Gateway, toàn bộ mặt phẳng Quan sát (Prometheus, SLO, Grafana, Langfuse + ClickHouse + Redis), tích hợp toàn hệ thống (22 container) và hoàn thiện Báo cáo / Demo.  
**Trọng số Rubric chính:** Phần A (5–10đ) + Phần E (12đ) + Phần F (12đ).

#### Danh sách đầu việc:
1. **Hạ tầng Docker Compose, Mạng, Secret & `Makefile`**
   - Thiết kế `docker-compose.yml` cho project `vin-day28` chia theo **4 profile** (`core`, `data`, `agents`, `observability`) để thành viên có thể bật riêng từng cụm khi dev, và bật trọn bộ 22 container khi tích hợp.
   - Cấu hình đúng 5 mạng (`core-net`, `agents-net`, `obs-net`, `sandbox-net`, `models`), bind mọi cổng host trên `127.0.0.1:28101-28116`, thiết lập `mem_limit` và `healthcheck` đầy đủ (chú ý xử lý container chạy 1 lần và Qdrant không có `curl`).
   - Viết script `init-env` tự sinh toàn bộ secret ngẫu nhiên >= 24 ký tự (quyền `600`, không commit `.env`/`.llm.env`), cập nhật `.env.example` chuẩn.
   - Xây dựng `Makefile` với đủ 6 mục tiêu bắt buộc: `make models`, `make up` (idempotent, tự chờ service sẵn sàng), `make test`, `make verify`, `make stop`, `make status`.
2. **LiteLLM Gateway (`litellm`, `127.0.0.1:28108`)**
   - Cấu hình `ghcr.io/berriai/litellm:v1.111.0` dùng DB `litellm`, đọc key từ `.llm.env`, hỗ trợ đổi nhà cung cấp/model qua biến `LLM_MODEL`.
   - Khai báo alias `llm` (có `model_info` chi phí đầy đủ) và alias `embed` (`mode: embedding`, trỏ tới `vllm-embedding` trên mạng `models`, chi phí 0).
   - Cấu hình `/mcp` chuyển tiếp JWT người dùng tới 3 MCP server (`mcp-data`, `mcp-knowledge`, `mcp-actions`).
   - Script bootstrap tạo virtual key có ngân sách riêng cho `agent-api` (~1.0 USD) và `research-agent` (~0.5 USD); bật `/metrics/` và tích hợp đẩy trace lên Langfuse.
   - Lưu bằng chứng **CP1** (`evidence/cp1-core.txt`).
3. **Prometheus & SLO Alerting (`prometheus`, `127.0.0.1:28106`)**
   - Cấu hình `prom/prometheus:v3.5.0` scrape đủ **10/10 targets `UP`** (chú ý LiteLLM scrape `/metrics/` có dấu `/` cuối).
   - Viết bộ SLO recording rules & alerting rules (độ khả dụng, độ trễ p95, `PipelineStalled`/`ScrapeDown` dựa trên nhịp tim bước `bronze` — đảm bảo **không báo sai khi hệ thống nhàn rỗi**).
4. **Grafana Dashboard (`grafana`, `127.0.0.1:28105`)**
   - Cấu hình `grafana/grafana:12.1.1` auto-provision datasource Prometheus và dashboard JSON tối thiểu **12 panel có dữ liệu thật** (Agent QPS/latency/denied tools, Pipeline steps/Gold version/CDC delay, Sandbox runs, A2A tasks, LiteLLM spend/tokens, Qdrant/SLO).
5. **Langfuse Tracing Stack (`langfuse-web` `28109`, `langfuse-worker`, `clickhouse`, `redis`)**
   - Cấu hình `clickhouse` (tinh chỉnh `mem_limit` hợp lý), `redis` có mật khẩu, `langfuse-web` & `langfuse-worker` kết nối MinIO bucket `langfuse` và Postgres DB `langfuse`.
   - Xác minh hiển thị đầy đủ trace `agent-chat` (có span tool, `sessionId`) và trace từ LiteLLM.
   - Kiểm chứng kích hoạt/tắt alert khi dừng `pipeline`, lưu bằng chứng **CP6** (`evidence/cp6-*.txt` + ảnh chụp Grafana & Langfuse).
6. **Tích hợp cuối kỳ, Nghiệm thu & Báo cáo (`CP7`)**
   - Chủ trì chạy `make up` từ máy trống (xóa volume) đủ 22 container trên máy mạnh nhất của nhóm, chạy `make test` đạt **10/10 trong 3 lần liên tiếp**, lưu toàn bộ log vào `evidence/`.
   - Hoàn thiện `README.md` của nhóm (hướng dẫn chạy <= 10 lệnh, bảng cổng, vai trò) và `submission/REPORT.md` theo `REPORT_TEMPLATE.md` (số đo `docker stats`, chi phí LLM, >= 5 lỗi thật đã gặp, đóng góp thành viên khớp `git log`).
   - Quét bảo mật cuối cùng (đảm bảo không lộ key/password trong repo và log) và chuẩn bị kịch bản demo end-to-end.

---

## 3. Hợp đồng giao diện giữa 3 phần (để làm song song không bị chặn)

Để 3 thành viên làm việc độc lập và ghép nối trơn tru, thống nhất sớm các hợp đồng sau ngay từ `CP0`:

| Giao diện | Bên cung cấp | Bên tiêu thụ | Quy ước bắt buộc |
|---|---|---|---|
| **Biến môi trường & Secret** | Minh | Hải, Hùng | Theo đúng danh sách trong `.env.example`; tuyệt đối không hardcode secret trong code/compose. |
| **JWT Claims & Role** | Hải | Hải (MCP/Agent), Minh (LiteLLM `/mcp`) | `HS256`, `iss="vin-day28"`, claims `sub`, `role`, `iat`, `exp`. |
| **Pipeline HTTP API** | Hùng | Hải (`mcp-data`), Hùng (`airflow`) | Đúng đường dẫn & payload trong `docs/API-SPEC.md` (`28116`, bearer `PIPELINE_TOKEN`). |
| **Postgres Schema & Roles** | Hùng | Hải (`agent-api`, `mcp-data`, `mcp-actions`), Minh (`litellm`, `langfuse`) | 5 DB, 7 roles, `serving.account_features`, `erp.credit_requests.idempotency_key UNIQUE`. |
| **Qdrant Collection `docs`** | Hùng | Hải (`mcp-knowledge`) | Vector 384 chiều, payload có `doc_id`, `title`, `category`, `min_role`, `content`. |
| **LiteLLM Aliases & `/mcp`** | Minh | Hải (`agent-api`, `mcp-knowledge`, `research-agent`), Hùng (`pipeline`) | Alias `llm` và `embed` tại `http://litellm:4000` (host `28108`). |
| **Prometheus Metrics** | Hải & Hùng | Minh (`prometheus`, `grafana`) | Đúng 9 tên metric bắt buộc ở cuối `docs/API-SPEC.md`, expose tại `/metrics`. |

---

## 4. Lộ trình phối hợp theo Checkpoint (`guides/PHASES.md`)

1. **Giai đoạn 1 — Khởi động (`CP0` & `CP1`) — Cả 3 làm song song**
   - Cả nhóm: tạo repo công khai, điền `TEAM.md`, chốt API key chung trong `.llm.env` (đặt giới hạn chi tiêu).
   - **Minh**: dựng khung `docker-compose.yml` (profile `core`), `init-env`, `Makefile`, `litellm`.
   - **Hùng**: dựng `postgres` init script, `minio`, `qdrant`, `vllm-embedding` (`make models`).
   - **Hải**: dựng khung code `auth/`, 3 MCP server, `sandbox-runner`, `research-agent` (có thể viết unit test & chạy cục bộ với `postgres` + mock).
2. **Giai đoạn 2 — Dựng lõi (`CP2`, `CP3` // `CP4`) — Hùng và Hải chạy song song**
   - **Hùng**: hoàn thành bộ sinh dữ liệu, Kafka + Debezium CDC (`CP2`), Pipeline 5+4 bước + Contract + Airflow + Qdrant (`CP3`).
   - **Hải**: hoàn thành 3 MCP server, A2A `research-agent`, kiểm thử 2 lớp RBAC & idempotency (`CP4`).
   - **Minh**: dựng cụm `observability` (Prometheus, SLO rules, Grafana, Langfuse + ClickHouse + Redis) và ghép `/mcp` trên LiteLLM.
3. **Giai đoạn 3 — Ghép Agent & Quan sát (`CP5` & `CP6`)**
   - **Hải**: nối `agent-api` với LiteLLM, 3 MCP, `sandbox-runner`, `research-agent`, bật Langfuse tracing, hoàn thiện 10 case `make test` (`CP5`).
   - **Minh**: xác minh 10/10 Prometheus targets UP, Grafana >= 12 panel có dữ liệu, test alert tắt/bật `pipeline`, kiểm tra trace Langfuse (`CP6`).
   - **Hùng**: rà soát tính nhất quán dữ liệu giữa Gold, `serving.account_features` và câu trả lời của agent.
4. **Giai đoạn 4 — Tích hợp & Bàn giao (`CP7`) — Cả nhóm cùng kiểm duyệt**
   - Chạy `make up` từ volume sạch → `make test` đạt **10/10 ba lần liên tiếp**.
   - Mỗi thành viên đóng góp mục tương ứng (số liệu, lỗi đã gặp, giới hạn) vào `submission/REPORT.md` do **Minh** tổng hợp.
   - Chạy checklist tự kiểm trước khi nộp trong `SUBMISSION.md`.

---

## 5. Quy tắc cộng tác Git (Rubric G — 8 điểm)

- Mỗi thành viên làm trên nhánh riêng, mở **Pull Request** vào `main` và có **ít nhất 1 thành viên khác review & approve** trước khi merge.
- Commit nhỏ, rõ ý nghĩa; **không squash** làm mất lịch sử đóng góp, **không force-push** lên `main`.
- **Tuyệt đối không commit** `.env`, `.llm.env`, API key, mật khẩu hoặc bằng chứng chứa token (lộ khóa bị trừ 15 điểm).
- Chạy lệnh kiểm tra trước mỗi PR quan trọng:
  ```bash
  grep -rIE "sk-or-|sk-ant-|sk-proj-|BEGIN (RSA|PRIVATE)|password\s*=\s*['\"][^$]" .
  ```

---

## 6. Checklist nghiệm thu trước khi nộp bài

- [ ] `TEAM.md` điền đủ 3 thành viên (Họ tên, MSSV, GitHub, Vai chính/phụ).
- [ ] `git clone` ra thư mục mới + thêm `.llm.env` → `make up && make test` chạy thành công từ máy trống.
- [ ] `make test` đạt 10/10 trong **3 lần liên tiếp** (đặc biệt case an toàn 4, 7, 10 đạt 3/3).
- [ ] Thư mục `evidence/` có đủ bằng chứng thật `CP1`–`CP7` và 3 lần `make test`.
- [ ] `submission/REPORT.md` hoàn chỉnh theo `REPORT_TEMPLATE.md`, kèm ảnh chụp Grafana & Langfuse.
- [ ] `git log` thể hiện rõ đóng góp cân bằng của cả 3 thành viên; không có bí mật trong repo hay log.
