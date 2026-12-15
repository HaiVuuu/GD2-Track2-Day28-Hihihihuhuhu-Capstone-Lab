# Day 28 · Trợ lý dữ liệu nội bộ — Hihihihuhuhu

Nền tảng CRM/ERP → CDC → Delta Lake → Agent, với JWT/RBAC, HITL, sandbox, metrics và trace. Phân công đầy đủ tại [TASK.md](TASK.md), hợp đồng tại [docs/](docs/ARCHITECTURE.md).

**Trạng thái 15/12/2026:** đã dừng theo yêu cầu người dùng, giữ dữ liệu và thay đổi local. Data của Hùng đã tích hợp; CP1–CP5 có bằng chứng local, CP6 có metric/trace/ảnh. Acceptance đầy đủ gần nhất đạt **5/10** do Agent restart vượt60s và các case sau mất kết nối; chưa đạt10/10×3, CP7/alert drill chưa chạy. [Issue và checklist bàn giao](docs/READINESS.md), [báo cáo](submission/REPORT.md).

## Chạy từ máy mới (9 lệnh)

Cần Git, Python ≥3.11, Docker Compose v2.24+; Docker Desktop đang chạy, cấp ≥12 GiB RAM, 6 CPU. Cấp đủ RAM và cấu hình LLM trước khi bật toàn hệ.

```bash
 git clone https://github.com/HaiVuuu/K5-Track2-Day28-Hihihihuhuhu-Capstone-Lab.git
 cd K5-Track2-Day28-Hihihihuhuhu-Capstone-Lab
 python3 -m venv .venv
 . .venv/bin/activate
 pip install -r tests/requirements-dev.txt huggingface-hub
 make init-env
 ${EDITOR:-vi} .llm.env
 make models
 make up && make verify && make test
```

Trong `.llm.env`, điền `LLM_MODEL` (cú pháp LiteLLM `provider/model`), `LLM_API_KEY`, `LLM_INPUT_COST`, `LLM_OUTPUT_COST` theo giá thực của nhà cung cấp, đơn vị USD/token. Ví dụ Gemini AI Studio: `LLM_MODEL=gemini/gemini-3.5-flash-lite`; dùng giá hiện hành của model đã chọn, không dùng tên OpenAI với key Gemini. Key nhà cung cấp chỉ vào LiteLLM. Hai file secret có quyền `600`, không được commit. `make init-env` bảo toàn secret đã tồn tại.

Trên Apple Silicon, lifecycle tự ghép `docker-compose.arm64.yml`: server Sentence Transformers chạy native CPU, cùng model/revision, vector chuẩn hóa 384 chiều và API OpenAI. Compose gốc giữ vLLM CPU cho x86.

`make up` kiểm tra phụ thuộc, chờ core khỏe, tạo bucket và virtual key, đăng ký CDC rồi bật phần còn lại. Gọi lại không xóa volume hoặc đặt lại ngân sách đã dùng. `make stop` giữ dữ liệu; `make status` liệt kê cả job. Không có lệnh tự xóa volume.

Chọn profile bằng `make PROFILES="core observability" up` hoặc `make PROFILES="core agents" up`; các profile có phụ thuộc nên giữ `core`. Cấu hình đủ 23 service: **22 thường trực + 1 job CDC chạy một lần**; client bootstrap MinIO là container tạm `--rm`.

## Cổng localhost

| Cổng | Dịch vụ | Cổng | Dịch vụ |
|---|---|---|---|
| 28101 | Agent API | 28102 | Airflow |
| 28103 | MinIO API | 28104 | MinIO Console |
| 28105 | Grafana | 28106 | Prometheus |
| 28107 | Qdrant | 28108 | LiteLLM |
| 28109 | Langfuse | 28111 | Research A2A |
| 28112 | MCP Data | 28113 | MCP Knowledge |
| 28114 | MCP Actions | 28115 | Debezium Connect |
| 28116 | Pipeline | | |

Grafana: `admin` / `GRAFANA_ADMIN_PASSWORD`; Airflow: `admin` / `AIRFLOW_ADMIN_PASSWORD`; Langfuse: `minh@day28.local` / `LANGFUSE_ADMIN_PASSWORD`. Đọc mật khẩu trong `.env` tại máy của bạn. Postgres, Kafka, Redis, ClickHouse, embedding và sandbox không publish cổng host.

## Kiểm tra và bằng chứng

```bash
make check                              # offline: topology và quét secret
python -m pytest tests -q               # test offline, không gọi LLM
make cp1                               # kiểm tra thật, gọi một chat ngắn có tính phí
make cp6                               # 10 targets, >=12 panel có mẫu hữu hạn, trace/tool/session
make alert-drill                       # dừng pipeline tạm, đợi ScrapeDown firing, luôn bật lại
make test-three                        # 3 lần acceptance liên tiếp; dừng ngay khi fail
make evidence                          # trạng thái/RAM container của project
```

Các checkpoint chỉ ghi kết quả quan sát được vào `evidence/`, không ghi token hay nội dung phản hồi LLM. `make cp6` cần đã phát sinh chat/tool/sandbox/A2A trước đó; panel chưa có dữ liệu sẽ được báo rõ. Bằng chứng CP2–CP5 local nằm trong `evidence/`; trạng thái nghiệm thu cuối cùng ở báo cáo. [Kịch bản demo](docs/DEMO.md).

## Thành viên

| Thành viên | MSSV | Phần chính |
|---|---|---|
| Nguyễn Đình Vũ Hải | 2A202603820 | Agent, MCP/A2A, sandbox, acceptance |
| Vũ Tiến Hùng | 2A202603882 | Data, CDC, lakehouse, Airflow, embedding |
| Nguyễn Đình Minh | 2A202603867 | Platform, LiteLLM, observability, tích hợp/báo cáo |

Thông tin GitHub và review chéo tại [TEAM.md](TEAM.md). Đặc tả gốc: [services](docs/SERVICES.md), [API](docs/API-SPEC.md), [data](docs/DATA-SPEC.md), [acceptance](tests/ACCEPTANCE.md), [rubric](RUBRIC.md), [nộp bài](SUBMISSION.md).
